"""Creates Grease Pencil from a sketch."""

import bpy
import numpy as np

from .shared.brush_sizes import UNITS_TO_METERS, radii_from_width
from .shared.grease_pencil_strokes import (
    StrokeData, _write_tail, add_strokes, new_grease_pencil, new_grease_pencil_object, srgb_to_linear)
from .playback import set_frames
from .sketch import rotation_matrices

_to_linear = np.vectorize(srgb_to_linear, otypes=[float])


def convert_stroke(stroke, layer) -> StrokeData:
    """The layer's transform is applied to the points and widths, so the result doesn't
    depend on how a renderer treats Grease Pencil layer transforms."""
    # Open Brush is Y up and left-handed, so swap Y and Z
    swap = [0, 2, 1]
    rotations = layer.rotation @ rotation_matrices(stroke.orientations)
    if stroke.has_point_colors:
        colors = _to_linear(stroke.colors)
    else:
        colors = np.tile([srgb_to_linear(c) for c in stroke.color[:3]], (len(stroke.positions), 1))
    return StrokeData(
        brush_guid=stroke.brush_guid,
        positions=layer.apply(stroke.positions)[:, swap] * UNITS_TO_METERS,
        radii=radii_from_width(stroke.brush_guid, stroke.size * stroke.scale * layer.scale, stroke.pressures),
        colors=colors,
        forwards=rotations[:, swap, 2],
        ups=rotations[:, swap, 1],
    )


def _write_replay_data(drawing, strokes, converted, layer_scale):
    """Keep the inputs that cannot be inferred from editable Blender radii."""
    def write(name, domain, values, integer=False):
        data = np.asarray(values, dtype=np.int32 if integer else np.float32)
        _write_tail(drawing, "open_brush_" + name, 'INT' if integer else 'FLOAT', domain, "value", data, 0)

    write("scale", 'CURVE', [s.scale * layer_scale for s in strokes])
    write("size", 'CURVE', [s.size for s in strokes])
    write("seed", 'CURVE', [s.seed for s in strokes], integer=True)
    write("alpha", 'CURVE', [s.color[3] for s in strokes])
    # A float32 round trip through meters can move a point across a particle
    # spawn threshold. Keep its original position in Open Brush units as well.
    positions = np.concatenate([s.positions for s in converted])[:, [0, 2, 1]] / UNITS_TO_METERS
    _write_tail(drawing, "open_brush_position", 'FLOAT_VECTOR', 'POINT', "vector",
                positions.astype(np.float32), 0)
    write("pressure", 'POINT', np.concatenate([s.pressures for s in strokes]))
    write("radius", 'POINT', np.concatenate([s.radii for s in converted]))
    # Preserve all 32 bits through Blender's signed integer attributes.
    write("time_ms", 'POINT', np.concatenate([s.timestamps for s in strokes]).view(np.int32), integer=True)


def append_drawing(gp, drawing, layer, timing=None):
    if not layer.strokes:
        return
    converted = [convert_stroke(s, layer) for s in layer.strokes]
    add_strokes(gp, drawing, converted)
    _write_replay_data(drawing, layer.strokes, converted, layer.scale)
    if timing:
        set_frames(drawing, np.concatenate([timing.frames(s) for s in layer.strokes]))


def create_grease_pencil(context, name, layers, timing=None) -> bpy.types.Object:
    gp = new_grease_pencil(name)
    # Strokes aren't shown before their keyframe
    frame = min(context.scene.frame_start, context.scene.frame_current)
    for layer in layers:
        gp_layer = gp.layers.new(layer.name)
        drawing = gp_layer.frames.new(frame).drawing
        append_drawing(gp, drawing, layer, timing)
        gp_layer.hide = not layer.visible

    ob = new_grease_pencil_object(name, gp)
    context.collection.objects.link(ob)
    if timing:
        timing.add_modifier(ob)
    return ob

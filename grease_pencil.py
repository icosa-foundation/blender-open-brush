"""Creates Grease Pencil from a sketch."""

import bpy
import numpy as np

from .shared.brush_sizes import UNITS_TO_METERS, radii_from_width
from .shared.grease_pencil_strokes import StrokeData, add_strokes, new_grease_pencil, srgb_to_linear
from .playback import set_frames
from .sketch import rotation_matrices

_to_linear = np.vectorize(srgb_to_linear, otypes=[float])


def _convert_stroke(stroke, layer) -> StrokeData:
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


def create_grease_pencil(context, name, layers, timing=None) -> bpy.types.Object:
    gp = new_grease_pencil(name)
    # Strokes aren't shown before their keyframe
    frame = min(context.scene.frame_start, context.scene.frame_current)
    for layer in layers:
        gp_layer = gp.layers.new(layer.name)
        drawing = gp_layer.frames.new(frame).drawing
        add_strokes(gp, drawing, [_convert_stroke(s, layer) for s in layer.strokes])
        if layer.strokes:
            # Radius already includes scale, but particle spacing depends on
            # the original pointer-to-canvas scale independently of width.
            scales = np.asarray([s.scale * layer.scale for s in layer.strokes], dtype=np.float32)
            drawing.attributes.new("open_brush_scale", 'FLOAT', 'CURVE').data.foreach_set("value", scales)
        if timing and layer.strokes:
            set_frames(drawing, np.concatenate([timing.frames(s) for s in layer.strokes]))
        gp_layer.hide = not layer.visible

    ob = bpy.data.objects.new(name, gp)
    context.collection.objects.link(ob)
    if timing:
        timing.add_modifier(ob)
    return ob

"""Reads a .tilt file and creates a Grease Pencil object from its brush strokes."""

import os
from dataclasses import dataclass

import bpy
import numpy as np

from .shared.brush_sizes import UNITS_TO_METERS, radii_from_width
from .shared.grease_pencil_strokes import StrokeData, add_strokes, new_grease_pencil, srgb_to_linear
from .shared.tilt import BadTilt, ControlPointColors, Tilt

_to_linear = np.vectorize(srgb_to_linear, otypes=[float])


@dataclass
class ImportResult:
    object: bpy.types.Object
    stroke_count: int
    skipped_count: int


def _rotation_matrices(quaternions) -> np.ndarray:
    """(n, 4) quaternions as x, y, z, w to (n, 3, 3) matrices. All-zero ones become identity."""
    q = np.array(quaternions, dtype=float)
    lengths = np.linalg.norm(q, axis=1)
    q[lengths == 0] = (0, 0, 0, 1)
    lengths[lengths == 0] = 1
    x, y, z, w = (q / lengths[:, None]).T
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ]).transpose(2, 0, 1)


class _Layer:
    """A layer's settings. Its transform is applied to the points and widths, so the result
    doesn't depend on how a renderer treats Grease Pencil layer transforms."""

    def __init__(self, name, metadata=None):
        metadata = metadata or {}
        self.name = metadata.get('Name') or name
        self.visible = metadata.get('Visible', True)
        position, rotation, scale = metadata.get('Transform') or ([0, 0, 0], [0, 0, 0, 1], 1)
        self.position = np.array(position, dtype=float)
        self.rotation = _rotation_matrices([rotation])[0]
        self.scale = abs(scale) or 1.0  # As in Open Brush. Older sketches have 0.
        self.strokes = []


def _read_layers(metadata) -> list:
    return [_Layer("Main" if i == 0 else f"Layer {i}", layer)
            for i, layer in enumerate(metadata.get('Layers') or [None])]


def _point_colors(stroke, count) -> np.ndarray:
    """sRGB colors for each point, combined as in Open Brush's Stroke.GetColor()."""
    base = np.array(stroke.brush_color[:3], dtype=float)
    colors = np.tile(base, (count, 1))
    override = getattr(stroke, 'control_point_colors', None)
    if isinstance(override, ControlPointColors) and override.mode != ControlPointColors.NONE:
        for i, color in enumerate(override.colors[:count]):
            if color is None:
                continue
            color = np.array(color[:3]) / 255
            if override.mode == ControlPointColors.REPLACE:
                colors[i] = color
            elif override.mode == ControlPointColors.MULTIPLY:
                colors[i] = base * color
            elif override.mode == ControlPointColors.ADD:
                colors[i] = np.minimum(base + color, 1)
    return colors


def _read_points(stroke) -> np.ndarray:
    """One row per control point: position (3), orientation (4), then any extensions.

    Reads the raw data, as making an object for every point is slow for big sketches.
    """
    _, count, raw = stroke.__dict__['_controlpoints']
    return np.frombuffer(raw, dtype='<f4').reshape(count, 7 + len(stroke.cp_ext_lookup)).astype(float)


def _convert_stroke(stroke, brush_guid, layer):
    """Returns a StrokeData, or None if the stroke can't be drawn."""
    points = _read_points(stroke)
    if len(points) < 2 or not np.isfinite(points[:, :7]).all():
        return None
    pressure_index = stroke.cp_ext_lookup.get('pressure')
    pressures = np.ones(len(points)) if pressure_index is None else points[:, 7 + pressure_index]
    width = stroke.brush_size * abs(getattr(stroke, 'scale', 1.0)) * layer.scale
    radii = radii_from_width(brush_guid, width, pressures)
    if not np.isfinite(radii).all():
        return None

    # Open Brush is Y up and left-handed, so swap Y and Z
    swap = [0, 2, 1]
    positions = layer.position + layer.scale * points[:, :3] @ layer.rotation.T
    rotations = layer.rotation @ _rotation_matrices(points[:, 3:7])
    colors = _point_colors(stroke, len(points))
    if (colors == colors[0]).all():
        colors = np.tile([srgb_to_linear(c) for c in colors[0]], (len(points), 1))
    else:
        colors = _to_linear(colors)
    return StrokeData(
        brush_guid=brush_guid,
        positions=positions[:, swap] * UNITS_TO_METERS,
        radii=radii,
        colors=colors,
        forwards=rotations[:, swap, 2],
        ups=rotations[:, swap, 1],
    )


def read_tilt(filepath):
    """Returns (layers, number of strokes skipped). Raises an exception if it isn't a valid .tilt file."""
    tilt = Tilt(filepath)
    brushes = [guid.lower() for guid in tilt.metadata.get('BrushIndex', [])]
    layers = _read_layers(tilt.metadata)
    skipped = 0
    for stroke in tilt.sketch.strokes:
        index = getattr(stroke, 'layer', 0)
        if index > len(layers) + 1000:
            raise BadTilt(f"Bad layer number {index}")
        while index >= len(layers):
            layers.append(_Layer(f"Layer {len(layers)}"))
        guid = brushes[stroke.brush_idx] if 0 <= stroke.brush_idx < len(brushes) else None
        converted = _convert_stroke(stroke, guid, layers[index])
        if converted is None:
            skipped += 1
        else:
            layers[index].strokes.append(converted)
    return layers, skipped


def import_tilt(context, filepath) -> ImportResult:
    """Import a sketch into the current collection, at life size."""
    # Read everything first, so a bad file leaves nothing behind
    layers, skipped = read_tilt(filepath)

    name = os.path.splitext(os.path.basename(filepath))[0]
    gp = new_grease_pencil(name)
    # Strokes aren't shown before their keyframe
    frame = min(context.scene.frame_start, context.scene.frame_current)
    for layer in layers:
        gp_layer = gp.layers.new(layer.name)
        add_strokes(gp, gp_layer.frames.new(frame).drawing, layer.strokes)
        gp_layer.hide = not layer.visible

    ob = bpy.data.objects.new(name, gp)
    context.collection.objects.link(ob)
    return ImportResult(ob, sum(len(layer.strokes) for layer in layers), skipped)

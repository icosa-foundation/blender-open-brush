"""Reads the brush strokes and layers from a .tilt file. Everything stays in Open Brush's own units and axes."""

from dataclasses import dataclass
from typing import Optional

import numpy as np

from .shared.tilt import BadTilt, ControlPointColors, Tilt


@dataclass
class SketchStroke:
    """A stroke, with one row or value per control point."""
    brush_guid: Optional[str]
    positions: np.ndarray     # (n, 3)
    orientations: np.ndarray  # (n, 4), as x, y, z, w
    pressures: np.ndarray
    timestamps: np.ndarray    # Milliseconds
    colors: np.ndarray        # (n, 3), sRGB
    color: tuple              # RGBA, sRGB. The stroke's color before any changes to individual points.
    size: float
    scale: float              # True width is size * scale
    seed: int

    @property
    def has_point_colors(self) -> bool:
        return bool((self.colors != self.color[:3]).any())


class Layer:
    def __init__(self, name, metadata=None):
        metadata = metadata or {}
        self.name = metadata.get('Name') or name
        self.visible = metadata.get('Visible', True)
        position, rotation, scale = metadata.get('Transform') or ([0, 0, 0], [0, 0, 0, 1], 1)
        self.position = np.array(position, dtype=float)
        self.rotation = rotation_matrices([rotation])[0]
        self.scale = abs(scale) or 1.0  # As in Open Brush. Older sketches have 0.
        self.strokes = []

    def apply(self, points) -> np.ndarray:
        """Layer space to scene space."""
        return self.position + self.scale * np.asarray(points, dtype=float) @ self.rotation.T


def rotation_matrices(quaternions) -> np.ndarray:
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


def _read_stroke(stroke, brush_guid) -> Optional[SketchStroke]:
    """Returns None if the stroke can't be drawn."""
    # Read the raw data, as making an object for every point is slow for big sketches.
    # Each row is position (3), orientation (4), then any extensions.
    _, count, raw = stroke.__dict__['_controlpoints']
    rows = np.frombuffer(raw, dtype='<f4').reshape(count, 7 + len(stroke.cp_ext_lookup))
    size, scale = stroke.brush_size, abs(getattr(stroke, 'scale', 1.0))
    if count < 2 or not np.isfinite(rows[:, :7]).all() or not np.isfinite([size, scale]).all():
        return None

    index = stroke.cp_ext_lookup.get('pressure')
    pressures = np.ones(count) if index is None else rows[:, 7 + index].astype(float)
    if not np.isfinite(pressures).all():
        return None
    index = stroke.cp_ext_lookup.get('timestamp')
    timestamps = np.zeros(count, dtype=np.uint32) if index is None else rows.view('<u4')[:, 7 + index]

    return SketchStroke(
        brush_guid=brush_guid,
        positions=rows[:, :3].astype(float),
        orientations=rows[:, 3:7].astype(float),
        pressures=pressures,
        timestamps=timestamps,
        colors=_point_colors(stroke, count),
        color=tuple(stroke.brush_color),
        size=size,
        scale=scale,
        seed=getattr(stroke, 'seed', 0),
    )


def read_tilt(filepath):
    """Returns (layers, number of strokes skipped, optional lighting metadata). Raises an exception if it isn't a valid .tilt file."""
    tilt = Tilt(filepath)
    brushes = [guid.lower() for guid in tilt.metadata.get('BrushIndex', [])]
    layers = [Layer("Main" if i == 0 else f"Layer {i}", metadata)
              for i, metadata in enumerate(tilt.metadata.get('Layers') or [None])]
    skipped = 0
    for raw_stroke in tilt.sketch.strokes:
        index = getattr(raw_stroke, 'layer', 0)
        if index > len(layers) + 1000:
            raise BadTilt(f"Bad layer number {index}")
        while index >= len(layers):
            layers.append(Layer(f"Layer {len(layers)}"))
        guid = brushes[raw_stroke.brush_idx] if 0 <= raw_stroke.brush_idx < len(brushes) else None
        stroke = _read_stroke(raw_stroke, guid)
        if stroke is None:
            skipped += 1
        else:
            layers[index].strokes.append(stroke)
    return layers, skipped, tilt.metadata.get("Lights")

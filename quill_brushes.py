"""Meshes for the brushes Open Brush uses for imported Quill drawings.

These place a fixed cross-section at every control point, turned to match its orientation.
See QuillFlatBrush.cs, QuillTubeBrush.cs and the Quill brush prefabs in Open Brush.
"""

import math
from dataclasses import dataclass

import numpy as np

from .sketch import rotation_matrices


@dataclass(frozen=True)
class _Tube:
    name: str
    sides: int
    first_angle: float
    radius: float = 1.0      # Multiplier
    flatness: float = 1.0    # Height divided by width
    hard_edges: bool = False


RIBBON = "c4f8b3e2-9d1a-5e7f-4c3b-8a6d2f9e1c7b"
TUBES = {
    "f1c4e3e7-2a9f-4b5d-8c3e-7d9a1f8e6b4c": _Tube("QuillCylinder", 7, math.pi / 2),
    "a2d5f6b8-9c1e-4f3a-7b8d-2e6c9f4a1d5b": _Tube("QuillEllipse", 7, math.pi / 2, flatness=0.3),
    "b3e7f8c2-4d5a-1e9b-6c8f-3a7d2f1e9c4b": _Tube("QuillCube", 4, -math.pi / 4, radius=math.sqrt(2), hard_edges=True),
}
NAMES = {RIBBON: "QuillRibbon", **{guid: tube.name for guid, tube in TUBES.items()}}


def _cross_section(guid):
    """Returns (offsets, normals, v), each with a row per vertex. Offsets and normals are
    (right, up) amounts. Pairs of vertices, 0-1, 2-3 and so on, are the sides."""
    if guid == RIBBON:
        return np.array([[-1.0, 0], [1, 0]]), np.array([[0.0, 1], [0, 1]]), np.array([0.0, 1])

    tube = TUBES[guid]
    turns = np.arange(tube.sides + 1) / tube.sides
    angles = turns * 2 * math.pi + tube.first_angle
    corners = -np.column_stack([np.sin(angles), np.cos(angles)])
    if tube.hard_edges:
        middles = angles[:-1] + math.pi / tube.sides
        normals = np.repeat(-np.column_stack([np.sin(middles), np.cos(middles)]), 2, axis=0)
    else:
        normals = np.repeat(corners, 2, axis=0)[1:-1]
    stretch = np.array([1, tube.flatness])
    normals = normals / stretch
    return (np.repeat(corners, 2, axis=0)[1:-1] * stretch * tube.radius,
            normals / np.linalg.norm(normals, axis=1)[:, None],
            np.repeat(turns, 2)[1:-1])


def build(stroke):
    """Returns (vertices, normals, triangles, UVs, RGBA colors) in layer space.

    Triangles are clockwise seen from the front, as in Unity.
    """
    offsets, normals, v = _cross_section(stroke.brush_guid)
    count, ring = len(stroke.positions), len(offsets)
    axes = rotation_matrices(stroke.orientations)[:, :, :2]  # Right and up
    radii = 0.5 * stroke.size * stroke.scale * np.clip(stroke.pressures, 0, 1)

    vertices = stroke.positions[:, None] + radii[:, None, None] * (offsets @ axes.transpose(0, 2, 1))
    vertex_normals = normals @ axes.transpose(0, 2, 1)

    width = max(stroke.size * stroke.scale, 1e-6)
    lengths = np.linalg.norm(np.diff(stroke.positions, axis=0), axis=1)
    u = np.concatenate([[0], np.cumsum(lengths)]) / width
    uvs = np.stack(np.broadcast_arrays(u[:, None], v[None]), axis=2)
    colors = np.column_stack([stroke.colors, np.full(count, stroke.color[3])])

    a = (np.arange(count - 1)[:, None] * ring + np.arange(0, ring, 2)[None]).ravel()
    b, c, d = a + 1, a + ring, a + ring + 1
    triangles = np.concatenate([np.column_stack([a, c, b]), np.column_stack([b, c, d])])
    return (vertices.reshape(-1, 3), vertex_normals.reshape(-1, 3), triangles, uvs.reshape(-1, 2),
            np.repeat(colors, ring, axis=0))

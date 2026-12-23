"""Imports a .tilt file into the current collection, at life size."""

import os
from dataclasses import dataclass

import bpy

from .brush_meshes import BrushLibrary, create_meshes, find_render_engine_package
from .grease_pencil import create_grease_pencil
from .sketch import read_tilt


class MeshesUnavailable(Exception):
    pass


@dataclass
class ImportResult:
    object: bpy.types.Object
    stroke_count: int
    skipped_count: int         # Damaged, or made nothing visible
    substitute_count: int = 0  # Drawn with a different brush


def import_tilt(context, filepath, as_mesh=False) -> ImportResult:
    library = None
    if as_mesh:
        package = find_render_engine_package()
        if package is None:
            raise MeshesUnavailable("Importing as meshes needs the Open Brush Render Engine add-on to be enabled")
        library = BrushLibrary(package)

    # Read everything first, so a bad file leaves nothing behind
    layers, skipped = read_tilt(filepath)
    count = sum(len(layer.strokes) for layer in layers)
    name = os.path.splitext(os.path.basename(filepath))[0]
    if not as_mesh:
        return ImportResult(create_grease_pencil(context, name, layers), count, skipped)
    root, empty, substitutes = create_meshes(context, name, layers, library)
    return ImportResult(root, count - empty, skipped + empty, substitutes)

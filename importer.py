"""Imports a .tilt file into the current collection, at life size."""

import os
from dataclasses import dataclass

import bpy

from .additive import boost_additive
from .brush_meshes import BrushLibrary, create_meshes, find_render_engine_package
from .camera_paths import import_paths
from .grease_pencil import create_grease_pencil
from .environment import create_world, settings
from .fog import add_fog
from .lighting import import_lights
from .playback import Playback
from .scene_objects import import_camera
from .sketch import read_tilt
from .widgets import Widgets


class MeshesUnavailable(Exception):
    pass


@dataclass
class ImportResult:
    object: bpy.types.Object
    stroke_count: int
    skipped_count: int         # Damaged, or made nothing visible
    missing: tuple = ()
    substitute_count: int = 0  # Drawn with a different brush


def import_tilt(context, filepath, as_mesh=False, use_lights=True, use_camera=False, use_fog=False,
                playback='OFF', use_paths=False, use_models=True, use_images=True, use_text=True, media_library="",
                open_brush=False, use_sky=True, additive_boost=None) -> ImportResult:
    library = None
    if as_mesh:
        package = find_render_engine_package()
        if package is None:
            raise MeshesUnavailable("Importing as meshes needs the Open Brush Render Engine add-on to be enabled")
        try:
            library = BrushLibrary(package)
        except ModuleNotFoundError as e:
            if e.name != package + ".openbrush.replay":
                raise
            raise MeshesUnavailable("Update the Open Brush Render Engine add-on to support stroke replay") from e

    # Read everything first, so a bad file leaves nothing behind
    layers, skipped, metadata = read_tilt(filepath)
    count = sum(len(layer.strokes) for layer in layers)
    name = os.path.splitext(os.path.basename(filepath))[0]
    timing = Playback(context.scene, layers, playback) if playback != 'OFF' else None
    if as_mesh:
        root, empty, substitutes = create_meshes(context, name, layers, library, timing, open_brush)
        if additive_boost is not None and not open_brush:
            boost_additive(root, additive_boost, library)
        lights, environment = settings(metadata)
        if use_lights:
            import_lights(context.scene, root, lights, metadata.get('LightIndex'), layers)
            create_world(context.scene, root, lights, environment)
        if use_fog:
            add_fog(context, environment)
        result = ImportResult(root, count - empty, skipped + empty, substitute_count=substitutes)
    else:
        result = ImportResult(create_grease_pencil(context, name, layers, timing), count, skipped)
        if open_brush:
            lights, environment = settings(metadata)
            if use_lights:
                import_lights(context.scene, result.object, lights, None, layers)
            if use_sky or use_lights:
                create_world(context.scene, result.object, lights if use_lights else {},
                             environment if use_sky else {})
    widgets = Widgets(context, result.object, layers, filepath, media_library)
    if use_models:
        widgets.models(metadata.get('ModelIndex'))
    if use_images:
        widgets.images(metadata.get('ImageIndex'))
    if use_text:
        widgets.text(metadata.get('TextWidgets'))
    result.missing = tuple(sorted(widgets.missing))
    if use_camera:
        import_camera(context.scene, result.object, metadata)
    if use_paths:
        import_paths(context.scene, result.object, metadata)
    return result

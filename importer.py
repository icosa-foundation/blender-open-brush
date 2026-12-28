"""Imports a .tilt file into the current collection, at life size."""

import os
from dataclasses import dataclass

import bpy

from .pipeline import create_strokes_steps, MeshesUnavailable
from .camera_paths import import_paths
from .environment import create_world, settings
from .fog import add_fog
from .lighting import import_lights
from .playback import Playback
from .scene_objects import import_camera
from .sketch import read_tilt
from .steps import run_steps
from .widgets import Widgets


@dataclass
class ImportResult:
    object: bpy.types.Object
    stroke_count: int
    skipped_count: int         # Damaged, or made nothing visible
    missing: tuple = ()
    substitute_count: int = 0  # Drawn with a different brush


def import_tilt(context, *args, **kwargs) -> ImportResult:
    return run_steps(import_tilt_steps(context, *args, **kwargs), context)


def import_tilt_steps(context, filepath, as_mesh=False, use_lights=None, use_camera=False, use_fog=False,
                      playback='OFF', use_paths=False, use_models=True, use_images=True, use_text=True,
                      media_library="", open_brush=False, use_sky=None, additive_boost=None, geometry=None):
    """Yields progress from 0 to 1 and returns an ImportResult.

    Lights and sky are on by default for meshes and the Open Brush renderer, which need them to look right.
    """
    geometry = geometry or ('MESH' if as_mesh else 'GREASE_PENCIL')
    if use_lights is None:
        use_lights = geometry == 'MESH' or open_brush
    if use_sky is None:
        use_sky = geometry == 'MESH' or open_brush
    # Read everything first, so a bad file leaves nothing behind
    layers, skipped, metadata = read_tilt(filepath)
    count = sum(len(layer.strokes) for layer in layers)
    name = os.path.splitext(os.path.basename(filepath))[0]
    timing = Playback(context.scene, layers, playback) if playback != 'OFF' and geometry != 'CURVE' else None
    root, empty, substitutes = yield from create_strokes_steps(
        context, name, layers, geometry, timing=timing, open_brush=open_brush, additive_boost=additive_boost)
    result = ImportResult(root, count - empty, skipped + empty, substitute_count=substitutes)
    if use_lights or use_sky or use_fog:
        lights, environment = settings(metadata)
        if use_lights:
            # The Open Brush renderer only supports these for meshes
            placed = metadata.get('LightIndex') if geometry == 'MESH' or not open_brush else None
            import_lights(context.scene, root, lights, placed, layers, layer_collections=geometry == 'MESH')
        if use_sky or use_lights:
            create_world(context.scene, root, lights if use_lights else {}, environment if use_sky else {})
        if use_fog:
            add_fog(context, environment)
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

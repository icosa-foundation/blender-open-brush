"""Saved lights in sketch space, including lights placed on individual layers."""

import math

import bpy
from mathutils import Matrix

from .scene_objects import attach, components, rotation, transform
from .shared.brush_sizes import UNITS_TO_METERS
from .shared.grease_pencil_strokes import srgb_to_linear

_LIGHT_TYPES = {0: "SPOT", 1: "SUN", 2: "POINT"}
_STROKE_TYPES = {'MESH', 'CURVE', 'GREASEPENCIL'}


def _light(root, name, kind, color, energy, pose, collection=None):
    rgb = [srgb_to_linear(max(0, c)) for c in color]
    strength = max(rgb)
    if not strength or energy <= 0:
        return None  # Open Brush saves disabled lights as black.
    data = bpy.data.lights.new(root.name + " " + name, kind)
    data.color = tuple(c / strength for c in rgb)
    data.energy = energy * strength
    return attach(root, data, pose, collection)


def _shadow_resolution(root):
    # Avoid exhausting Eevee's shadow atlas on large sketches, while keeping
    # Blender's millimetre detail for small ones. Bounds are in sketch metres.
    corners = [tuple(c) for ob in (root, *root.children) if ob.type in _STROKE_TYPES for c in ob.bound_box]
    span = max((max(axis) - min(axis) for axis in zip(*corners)), default=0)
    return max(0.001, span / 2048)


def import_lights(scene, root, lights, widgets, layers, layer_collections):
    # Store object references so edits and renames survive, and later imports
    # replace the two brush roles without picking up unrelated scene lights.
    scene["open_brush_lighting"] = True
    for key in ("Shadow", "NoShadow"):
        role = "open_brush_sun_" + key
        if role in scene:
            del scene[role]
        entry = lights.get(key)
        if not isinstance(entry, dict):
            continue
        color = components(entry.get("Color"), 3)
        rot = rotation(entry.get("Orientation"))
        if color and rot:
            # Color includes intensity. Lambertian reflectance divides irradiance by pi.
            sun = _light(root, key, 'SUN', color, math.pi, rot.to_matrix().to_4x4())
            if sun:
                scene[role] = sun
                sun = sun.data
                sun.use_shadow = key == "Shadow"
                if sun.use_shadow and hasattr(sun, "shadow_maximum_resolution"):
                    sun.shadow_maximum_resolution = _shadow_resolution(root)

    if not isinstance(widgets, list):
        return
    for entry in widgets:
        if not isinstance(entry, dict):
            continue
        light_type = entry.get('PunctualLightType')
        kind = _LIGHT_TYPES.get(light_type) if isinstance(light_type, int) else None
        color = components(entry.get('LightColor'), 3)
        intensity = entry.get('Intensity')
        pose = transform(entry.get('Transform'))
        if not kind or not color or pose is None:
            continue
        if not isinstance(intensity, (int, float)) or not 0 < intensity < 1e10:
            continue
        index = entry.get('LayerId', 0)
        collection = None
        visible = True
        if isinstance(index, int) and 0 <= index < len(layers):
            layer = layers[index]
            if layer_collections:
                collection = root.users_collection[0].children[index]
            else:
                visible = layer.visible
            layer_pose = Matrix.LocRotScale(layer.position, Matrix(layer.rotation), (layer.scale,) * 3)
            pose = layer_pose @ pose
        # Approximate punctual intensity with an inverse-square source in metres.
        power = math.pi if kind == 'SUN' else 4 * math.pi * UNITS_TO_METERS ** 2
        obj = _light(root, kind.title(), kind, color, intensity * power, pose, collection)
        if not obj:
            continue
        obj.hide_viewport = obj.hide_render = not visible
        if kind == 'SUN':
            continue
        data = obj.data
        distance = entry.get('Range')
        if isinstance(distance, (float, int)) and 0 < distance < 1e10:
            data.use_custom_distance = True
            data.cutoff_distance = distance * UNITS_TO_METERS
        if kind == 'SPOT':
            outer, inner = entry.get('OuterConeAngle'), entry.get('InnerConeAngle')
            if isinstance(outer, (float, int)) and 0 < outer <= 180:
                data.spot_size = math.radians(outer)
                if isinstance(inner, (float, int)) and 0 <= inner <= outer:
                    data.spot_blend = 1 - inner / outer

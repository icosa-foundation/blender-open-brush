"""Open Brush stores the two directional lights in sketch space, like the strokes."""

import math

import bpy
from mathutils import Quaternion, Vector

from .shared.grease_pencil_strokes import srgb_to_linear


def _components(value, count):
    if (isinstance(value, list) and len(value) >= count
            and all(isinstance(x, (int, float)) and -1e10 < x < 1e10 for x in value[:count])):
        return value[:count]
    return None


def import_lights(scene, root, lights):
    if not isinstance(lights, dict):
        return

    # Ambient is a Color32. Use a separate World so a shared node tree isn't edited.
    ambient = _components(lights.get("Ambient"), 3)
    if ambient and all(0 <= c <= 255 for c in ambient):
        world = bpy.data.worlds.new(root.name + " Ambient")
        if bpy.app.version < (5, 0, 0):
            world.use_nodes = True
        rgb = tuple(srgb_to_linear(c / 255) for c in ambient)
        world.color = rgb
        background = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
        background.inputs['Color'].default_value = (*rgb, 1)
        if scene.world and scene.world.users == 1:
            scene.world.use_fake_user = True
        scene.world = world

    for key in ("Shadow", "NoShadow"):
        entry = lights.get(key)
        if not isinstance(entry, dict):
            continue
        color = _components(entry.get("Color"), 3)
        orientation = _components(entry.get("Orientation"), 4)
        if not color or not orientation or not any(orientation):
            continue

        # Color already includes intensity. Split HDR values into tint and energy.
        # A unit Lambertian surface returns irradiance / pi at normal incidence.
        rgb = [srgb_to_linear(max(0, c)) for c in color]
        strength = max(rgb)
        if not strength:
            continue  # Open Brush saves disabled lights as black.
        sun = bpy.data.lights.new(root.name + " " + key, 'SUN')
        sun.color = tuple(c / strength for c in rgb)
        sun.energy = math.pi * strength
        sun.use_shadow = key == "Shadow"
        ob = bpy.data.objects.new(sun.name, sun)
        ob.parent = root
        # Unity emits along +Z, Blender along -Z. Swap Y/Z as for the strokes.
        x, y, z, w = orientation
        direction = Quaternion((w, x, y, z)).normalized() @ Vector((0, 0, 1))
        ob.rotation_mode = 'QUATERNION'
        ob.rotation_quaternion = direction.xzy.to_track_quat('-Z', 'Y')
        root.users_collection[0].objects.link(ob)

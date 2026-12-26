"""Convert Open Brush scene transforms into Blender camera and light transforms."""

import math

import bpy
from mathutils import Matrix, Quaternion, Vector

from .shared.brush_sizes import UNITS_TO_METERS


def components(value, count):
    if (isinstance(value, list) and len(value) >= count
            and all(isinstance(x, (int, float)) and -1e10 < x < 1e10 for x in value[:count])):
        return value[:count]
    return None


def rotation(value):
    q = components(value, 4)
    if q and any(q):
        x, y, z, w = q
        return Quaternion((w, x, y, z)).normalized()
    return None


def transform(value):
    if not isinstance(value, list) or len(value) != 3:
        return None
    pos, rot, scale = components(value[0], 3), rotation(value[1]), value[2]
    if pos and rot and isinstance(scale, (int, float)) and 0 < scale < 1e10:
        return Matrix.LocRotScale(Vector(pos), rot, Vector((scale,) * 3))
    return None


def camera_rotation(pose):
    # Swap Unity Y/Z in world space. Local +Y is up in both cameras, but
    # forward is +Z in Unity and -Z in Blender. Keep camera roll as well.
    rot = pose.to_quaternion().to_matrix()
    right, up, forward = (v.xzy for v in rot.col)
    return Matrix((right, up, -forward)).transposed().to_quaternion()


def attach(root, data, pose, collection=None):
    ob = bpy.data.objects.new(data.name, data)
    ob.parent = root
    ob.location = pose.translation.xzy * UNITS_TO_METERS
    ob.rotation_mode = 'QUATERNION'
    ob.rotation_quaternion = camera_rotation(pose)
    (collection or root.users_collection[0]).objects.link(ob)
    return ob


def import_camera(scene, root, metadata):
    pose = transform(metadata.get('ThumbnailCameraTransformInRoomSpace'))
    old = metadata.get('ThumbnailCameraTransform')
    if pose is None and isinstance(old, dict):
        pose = transform([old.get('position'), old.get('orientation'), 1])
    if pose is None:
        return
    room = transform(metadata.get('SceneTransformInRoomSpace'))
    if room is not None:
        pose = room.inverted_safe() @ pose
    camera = bpy.data.cameras.new(root.name + " Thumbnail")
    # Open Brush's CameraConfig default. The thumbnail doesn't store the FOV.
    camera.sensor_fit = 'VERTICAL'
    camera.lens = camera.sensor_height / (2 * math.tan(math.radians(40)))
    camera.clip_start = 0.01
    scene.camera = attach(root, camera, pose)

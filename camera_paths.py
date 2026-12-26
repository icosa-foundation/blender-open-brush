"""Sample Open Brush's Hermite paths into editable camera and lens keys."""

import math

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from .scene_objects import attach, camera_rotation, transform
from .shared.brush_sizes import UNITS_TO_METERS


def _hermite(t, a, u, b, v):
    return a + t * (u + t * (3 * (b - a) - 2 * u - v + t * (2 * (a - b) + u + v)))


def _controls(path, kind, convert, default, params, distances):
    # Speed, rotation and FOV splines interpolate by arc length, not segment t.
    controls = []
    for item in path.get(kind + 'Knots') or []:
        if isinstance(item, dict):
            t = item.get('PathTValue')
            if isinstance(t, (float, int)) and math.isfinite(t):
                value = convert(item)
                if value is not None:
                    controls.append((t, value))
    if not controls:
        return [default] * len(params)
    controls.sort(key=lambda pair: pair[0])
    knots, values = zip(*controls)
    values = np.array(values, dtype=float)
    if kind == 'Rotation':
        for i in range(1, len(values)):
            if np.dot(values[i], values[i - 1]) < 0:
                values[i] *= -1
    if len(values) == 1:
        return [values[0]] * len(params)
    d = np.interp(knots, params, distances)
    i = np.searchsorted(d, distances, side='right').clip(1, len(d) - 1)
    t = ((distances - d[i-1]) / np.maximum(d[i] - d[i-1], 1e-10)).clip(0, 1)
    if values.ndim == 2:
        t = t[:, None]
    a, b = values[i-1], values[i]
    return _hermite(t, a, (b - values[(i-2).clip(0)]) / 2,
                    b, (values[(i+1).clip(max=len(values)-1)] - a) / 2)


def _slider(item, key, length, low, high):
    value = item.get(key)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return low + (high - low) * min(1, max(0, value / length))


def _animate(scene, root, path, room, index):
    positions, tangents = [], []
    for knot in path.get('PathKnots') or []:
        if not isinstance(knot, dict):
            continue
        pose = transform(knot.get('Xf'))
        length = knot.get('TangentMagnitude', 0)
        if pose is None or not isinstance(length, (int, float)) or not math.isfinite(length):
            continue
        local = room @ pose
        positions.append(tuple(local.translation))
        # CameraPathPositionKnot prefab uses a tangent scalar of four.
        tangents.append(tuple(local.to_quaternion() @ Vector((0, 0, length * 4))))
    if len(positions) < 2:
        return
    points, tangents = np.array(positions), np.array(tangents)
    # Match CameraPath's 30 positions per segment, including the shared end.
    params = np.linspace(0, len(points)-1, 29 * (len(points)-1) + 1)
    i = np.minimum(params.astype(int), len(points)-2)
    locations = _hermite((params-i)[:, None], points[i], tangents[i], points[i+1], tangents[i+1])
    steps = np.linalg.norm(np.diff(locations, axis=0), axis=1)
    distances = np.r_[0, steps.cumsum()]
    if distances[-1] < 1e-7:
        return

    def orientation(item):
        pose = transform(item.get('Xf'))
        if pose is not None:
            return tuple(camera_rotation(room @ pose))

    forward = Vector(points[1] - points[0]).xzy
    rotations = _controls(path, 'Rotation', orientation, tuple(forward.to_track_quat('-Z', 'Z')), params, distances)
    # Metadata stores slider lengths. The defaults and ranges are from the knot prefabs.
    speeds = _controls(path, 'Speed', lambda k: _slider(k, 'Speed', 20, 0.05, 100), 2, params, distances)
    fovs = _controls(path, 'Fov', lambda k: _slider(k, 'Fov', 5, 10, 140), 80, params, distances)
    speeds = np.maximum(speeds, 0.05)
    seconds = np.r_[0, (2 * steps / (speeds[:-1] + speeds[1:])).cumsum()]
    fps = scene.render.fps / scene.render.fps_base
    frames = scene.frame_start + seconds * fps
    data = bpy.data.cameras.new(f"{root.name} Path {index}")
    data.sensor_fit = 'VERTICAL'
    data.clip_start = 0.01
    camera = attach(root, data, Matrix.Identity(4))
    for frame, pos, rot, fov in zip(frames, locations, rotations, fovs):
        camera.location = Vector(pos).xzy * UNITS_TO_METERS
        camera.rotation_quaternion = Quaternion(rot).normalized()
        data.lens = data.sensor_height / (2 * math.tan(math.radians(min(140, max(10, fov))) / 2))
        camera.keyframe_insert('location', frame=frame)
        camera.keyframe_insert('rotation_quaternion', frame=frame)
        data.keyframe_insert('lens', frame=frame)
    scene.frame_end = max(scene.frame_end, math.ceil(frames[-1]))
    return camera


def import_paths(scene, root, metadata):
    room = transform(metadata.get('SceneTransformInRoomSpace'))
    inverse = room.inverted_safe() if room is not None else Matrix.Identity(4)
    first = None
    for i, path in enumerate(metadata.get('CameraPaths') or [], 1):
        if isinstance(path, dict):
            camera = _animate(scene, root, path, inverse, i)
            if camera and first is None:
                first = camera
    if first:
        scene.camera = first
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)

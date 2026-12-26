"""Reveal strokes from their control point times without duplicating drawings per frame."""

import math

import bpy
import numpy as np
from mathutils.kdtree import KDTree

ATTRIBUTE = "open_brush_frame"


class Playback:
    def __init__(self, scene, layers, mode):
        times = [s.timestamps for layer in layers for s in layer.strokes]
        self.start = scene.frame_start
        self.first = min((int(t.min()) for t in times), default=0)
        duration = max((int(t.max()) for t in times), default=0) - self.first
        if mode == 'FIT':
            self.rate = (scene.frame_end - self.start) / max(1, duration)
        else:
            self.rate = scene.render.fps / scene.render.fps_base / 1000
            scene.frame_end = max(scene.frame_end, self.start + math.ceil(duration * self.rate))
        self.group = None

    def frames(self, stroke):
        return self.start + np.rint((stroke.timestamps.astype(float) - self.first) * self.rate)

    def mesh_frames(self, stroke, vertices):
        # Brush-generated mesh topology is independent of control point count.
        tree = KDTree(len(stroke.positions))
        for i, co in enumerate(stroke.positions):
            tree.insert(co, i)
        tree.balance()
        points = np.fromiter((tree.find(co)[1] for co in vertices), dtype=np.int32, count=len(vertices))
        return self.frames(stroke)[points]

    def add_modifier(self, ob):
        if self.group is None:
            self.group = _group()
        ob.modifiers.new("Open Brush Playback", 'NODES').node_group = self.group


def set_frames(data, frames):
    attr = data.attributes.new(ATTRIBUTE, 'FLOAT', 'POINT')
    attr.data.foreach_set('value', np.asarray(frames, dtype=np.float32))


def _group():
    group = bpy.data.node_groups.new("Open Brush Playback", 'GeometryNodeTree')
    group.is_modifier = True
    for direction in ('INPUT', 'OUTPUT'):
        group.interface.new_socket("Geometry", in_out=direction, socket_type='NodeSocketGeometry')

    def node(kind, x, y):
        n = group.nodes.new(kind)
        n.location = (x, y)
        return n

    start = node('NodeGroupInput', -200, 220)
    end = node('NodeGroupOutput', 420, 220)
    reveal = node('GeometryNodeInputNamedAttribute', -420, 20)
    reveal.data_type = 'FLOAT'
    reveal.inputs['Name'].default_value = ATTRIBUTE
    clock = node('GeometryNodeInputSceneTime', -420, -180)
    future = node('ShaderNodeMath', -150, 20)
    future.operation = 'GREATER_THAN'
    delete = node('GeometryNodeDeleteGeometry', 130, 220)
    delete.domain = 'POINT'
    link = group.links.new
    link(start.outputs[0], delete.inputs['Geometry'])
    link(reveal.outputs['Attribute'], future.inputs[0])
    link(clock.outputs['Frame'], future.inputs[1])
    link(future.outputs[0], delete.inputs['Selection'])
    link(delete.outputs[0], end.inputs[0])
    return group

"""Optional depth fog for Blender's compositor. Leave sky pixels alone."""

import bpy

from .environment import color32
from .shared.brush_sizes import UNITS_TO_METERS
from .shared.open_brush_materials.glow import _compositor


def add_fog(context, env):
    density = env.get('FogDensity')
    color = color32(env.get('FogColor'))
    if not color or not isinstance(density, (float, int)) or not 0 < density < 1e6:
        return
    scene = context.scene
    context.view_layer.use_pass_z = True
    tree, final = _compositor(scene)
    if any(n.get('open_brush_fog') for n in tree.nodes):
        return
    scene.render.use_compositing = True
    layers = tree.nodes.new('CompositorNodeRLayers')
    layers.scene = scene
    layers.layer = context.view_layer.name
    x, y = final.node.location
    layers.location = (x - 1100, y - 400)
    link = tree.links.new
    depth = layers.outputs['Depth']
    modern = bpy.app.version >= (5, 0, 0)

    def math_node(op, source, offset, value=None):
        node = tree.nodes.new('ShaderNodeMath' if modern else 'CompositorNodeMath')
        node.operation = op
        node.location = (x - offset, y - 400)
        link(source, node.inputs[0])
        if value is not None:
            node.inputs[1].default_value = value
        return node.outputs[0]

    # A missing surface has effectively infinite depth. Map that to zero fog.
    distance = math_node('LESS_THAN', depth, 900, 1e8)
    distance = math_node('MULTIPLY', distance, 730)
    link(depth, distance.node.inputs[1])
    exponent = math_node('MULTIPLY', distance, 560, -density / UNITS_TO_METERS)
    transmission = math_node('EXPONENT', exponent, 390)
    mix = tree.nodes.new('ShaderNodeMix' if modern else 'CompositorNodeMixRGB')
    mix['open_brush_fog'] = True
    mix.label = "Open Brush Fog"
    mix.location = (x - 200, y)
    if modern:
        mix.data_type = 'RGBA'
    a, b, output = (6, 7, 2) if modern else (1, 2, 0)
    mix.inputs[a].default_value = color
    link(transmission, mix.inputs[0])
    link(final.links[0].from_socket if final.is_linked else layers.outputs['Image'], mix.inputs[b])
    link(mix.outputs[output], final)

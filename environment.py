"""Preset defaults and sketch overrides for the Blender World."""

import json
from pathlib import Path

import bpy
from mathutils import Vector

from .scene_objects import components, rotation
from .shared.grease_pencil_strokes import srgb_to_linear

PRESETS = json.loads(Path(__file__).with_name("environments.json").read_text())


def settings(metadata):
    preset = PRESETS.get(str(metadata.get('EnvironmentPreset')).lower(), {})
    lights = metadata.get('Lights')
    if not isinstance(lights, dict) or not lights:
        lights = preset.get('Lights', {})
    environment = preset.get('Environment', {}).copy()
    custom = metadata.get('Environment')
    if isinstance(custom, dict):
        environment.update({k: v for k, v in custom.items() if v is not None})
    return lights, environment


def color32(value):
    rgb = components(value, 3)
    if rgb and all(0 <= c <= 255 for c in rgb):
        return tuple(srgb_to_linear(c / 255) for c in rgb) + (1,)


def create_world(scene, root, lights, env):
    ambient = color32(lights.get('Ambient'))
    colors = env.get('GradientColors')
    sky = [color32(c) for c in colors] if isinstance(colors, list) and len(colors) == 2 else []
    if not ambient and not (sky and all(sky)):
        return
    world = bpy.data.worlds.new(root.name + " Ambient")
    if bpy.app.version < (5, 0, 0):
        world.use_nodes = True
    tree = world.node_tree
    bg = next(n for n in tree.nodes if n.type == 'BACKGROUND')
    if ambient:
        bg["open_brush_ambient"] = True
        world.color = ambient[:3]
        bg.inputs['Color'].default_value = ambient
    if sky and all(sky):
        def node(kind, x, y):
            n = tree.nodes.new('ShaderNode' + kind)
            n.location = (bg.location.x + x, bg.location.y + y)
            return n

        # LinearGradient.shader uses (dot(ray, rotated up) + 1) / 2.
        skew = rotation(env.get('GradientSkew'))
        axis = Vector((0, 1, 0))
        if skew:
            axis = skew @ axis
        coords = node('TexCoord', -1250, -220)
        dot = node('VectorMath', -1040, -220)
        # Mark the sky nodes for the Open Brush renderer, which reads their
        # values without running Blender's World shader.
        dot["open_brush_sky_axis"] = True
        dot.operation = 'DOT_PRODUCT'
        dot.inputs[1].default_value = axis.xzy
        link = tree.links.new
        link(coords.outputs['Generated'], dot.inputs[0])
        factor = node('Math', -830, -220)
        factor.operation = 'MULTIPLY_ADD'
        link(dot.outputs['Value'], factor.inputs[0])
        factor.inputs[1].default_value = factor.inputs[2].default_value = 0.5
        ramp = node('ValToRGB', -620, -220)
        ramp["open_brush_sky_ramp"] = True
        ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = sky
        # Open Brush interpolates in sRGB. Sample the curve in linear space
        # so Blender's ramp doesn't brighten the middle of the gradient.
        lo, hi = colors
        for i in range(1, 8):
            t = i / 8
            stop = ramp.color_ramp.elements.new(t)
            stop.color = color32([a + (b - a) * t for a, b in zip(lo[:3], hi[:3])])
        link(factor.outputs[0], ramp.inputs[0])

        # Keep the visible sky independent of the ambient illumination.
        path = node('LightPath', -850, 350)
        mix = node('MixRGB', -220, 50)
        mix["open_brush_ambient"] = True
        mix.inputs[1].default_value = bg.inputs['Color'].default_value
        link(path.outputs['Is Camera Ray'], mix.inputs[0])
        link(ramp.outputs[0], mix.inputs[2])
        link(mix.outputs[0], bg.inputs['Color'])
        intensity = env.get('ReflectionIntensity')
        if isinstance(intensity, (float, int)) and 0 <= intensity < 1e6:
            reflection = node('Math', -460, 340)
            reflection.operation = 'MULTIPLY_ADD'
            link(path.outputs['Is Glossy Ray'], reflection.inputs[0])
            reflection.inputs[1].default_value = intensity - 1
            reflection.inputs[2].default_value = 1
            link(reflection.outputs[0], bg.inputs['Strength'])
    if scene.world and scene.world.users == 1:
        scene.world.use_fake_user = True
    scene.world = world

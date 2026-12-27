"""Combine paired ribbon faces and approximate additive overlaps in EEVEE."""

import bpy
from mathutils import Vector

from .shared.open_brush_materials.brushes import load_brushes
from .shared.open_brush_materials.expr import ONE, const, make, symbol
from .shared.open_brush_materials.nodes import NodeWriter

BOOST = "Additive Boost"
MAX_BOOST = 4.0


def _drive(socket, root, expression):
    driver = socket.driver_add('default_value').driver
    var = driver.variables.new()
    var.name = 'boost'
    var.type = 'SINGLE_PROP'
    var.targets[0].id = root
    var.targets[0].data_path = f'["{BOOST}"]'
    driver.expression = expression


def _paired_emission(tree, original, location):
    """Fold coincident ribbon faces together before EEVEE adds other strokes."""
    name = "Open Brush · Ribbon faces"
    group = next((g for g in bpy.data.node_groups if g.get("open_brush_ribbon_faces")), None)
    if group is None:
        group = bpy.data.node_groups.new(name, 'ShaderNodeTree')
        group["open_brush_ribbon_faces"] = True
        for direction in ('INPUT', 'OUTPUT'):
            group.interface.new_socket("Color", in_out=direction, socket_type='NodeSocketColor')

        def channels(w):
            split = w.new('ShaderNodeSeparateColor', 1)
            group.links.new(w.new('NodeGroupInput').outputs[0], split.inputs[0])
            return split.outputs

        def pair(x):
            # Sum two identical samples in sRGB. Preserve existing HDR peaks.
            display = make('mul', const(2), make('to_srgb', x))
            return make('max', x, make('to_linear', make('min', ONE, display)))

        writer = NodeWriter(group, {'rgb': channels})
        rgb = [pair(symbol('rgb', i)) for i in range(3)]
        result = writer.combine(*rgb, 'ShaderNodeCombineColor')
        group.links.new(result, writer.new('NodeGroupOutput', 10).inputs[0])
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = group
    node.location = location
    tree.links.new(original, node.inputs[0])
    return node.outputs[0]


def _boost_material(source, root, paired):
    # Keep glTF materials and other sketches sharing the original untouched.
    material = source.copy()
    material.name = source.name + " (.tilt additive)"
    material.pop("open_brush", None)
    tree = material.node_tree
    for node in list(tree.nodes):
        if node.type not in {'EMISSION', 'BSDF_PRINCIPLED'}:
            continue
        color = node.inputs['Color' if node.type == 'EMISSION' else 'Emission Color']
        if not color.is_linked:
            continue
        original = color.links[0].from_socket
        if paired:
            original = _paired_emission(tree, original, node.location + Vector((-560, -350)))
        # A compromise across single strokes, coloured surfaces and overlaps.
        # Lighten keeps HDR values above 1 intact for optional bloom.
        gamma = tree.nodes.new("ShaderNodeGamma")
        gamma.inputs[1].default_value = 0.7
        gamma.location = node.location + Vector((-360, -350))
        mix = tree.nodes.new("ShaderNodeMixRGB")
        mix.blend_type = 'LIGHTEN'
        mix.label = BOOST
        mix.location = node.location + Vector((-180, -350))
        tree.links.new(original, gamma.inputs[0])
        tree.links.new(original, mix.inputs[1])
        tree.links.new(gamma.outputs[0], mix.inputs[2])
        tree.links.new(mix.outputs[0], color)
        # The optional boost only approximates overlaps between separate strokes.
        _drive(mix.inputs[0], root, "min(boost, 1.0)")
        strength = node.inputs['Strength' if node.type == 'EMISSION' else 'Emission Strength']
        if not strength.is_linked:
            _drive(strength, root, f"{strength.default_value} * max(1.0, boost)")
    return material


def boost_additive(root, strength, library, objects=None, live=False):
    variants = {}
    for obj in (root.children if objects is None else objects):
        if obj.type != 'MESH' or not obj.active_material:
            continue
        source = obj.active_material
        brush = load_brushes().get(source.get("open_brush"))
        if not brush or not brush["blend"].startswith("add"):
            continue
        desc = library.find(obj.data.get("open_brush_guid"))
        # A number of particles and tubes also set m_RenderBackfaces, but
        # only quad strips generate matching front and rear faces here.
        paired = bool(desc and desc.prefab_class.startswith("QuadStrip") and desc.m_RenderBackfaces
                      and not desc.m_BackfaceHueShift and brush["double_sided"])
        if BOOST not in root:
            root[BOOST] = float(strength)
            root.id_properties_ui(BOOST).update(min=0., max=MAX_BOOST, default=0.,
                description="Zero keeps only the ribbon correction. Values above one also multiply emission")
        key = (source, paired)
        if key not in variants:
            # A live stream adds batches over many timer ticks. Reuse the
            # driven material without touching previously received objects.
            cache_key = "ob_add_" + obj.data["open_brush_guid"]
            variant = root.get(cache_key) if live else None
            if not isinstance(variant, bpy.types.Material):
                variant = _boost_material(source, root, paired)
                if live:
                    root[cache_key] = variant
            variants[key] = variant
        variant = variants[key]
        if source.max_vertex_displacement > variant.max_vertex_displacement:
            variant.max_vertex_displacement = source.max_vertex_displacement
        obj.active_material = variant

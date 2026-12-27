"""Optional EEVEE approximation of Open Brush's display-space addition."""

from mathutils import Vector

from .shared.open_brush_materials.brushes import load_brushes

BOOST = "Additive Boost"


def _boost_material(source, root):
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
        driver = mix.inputs[0].driver_add('default_value').driver
        driver.type = 'AVERAGE'
        var = driver.variables.new()
        var.type = 'SINGLE_PROP'
        var.targets[0].id = root
        var.targets[0].data_path = f'["{BOOST}"]'
    return material


def boost_additive(root, strength):
    variants = {}
    for obj in root.children:
        if obj.type != 'MESH' or not obj.active_material:
            continue
        source = obj.active_material
        brush = load_brushes().get(source.get("open_brush"))
        if not brush or not brush["blend"].startswith("add"):
            continue
        if not variants:
            root[BOOST] = float(strength)
            root.id_properties_ui(BOOST).update(min=0., max=1., default=0.,
                description="Approximate gamma-space blending. Zero restores linear addition")
        if source not in variants:
            variants[source] = _boost_material(source, root)
        obj.active_material = variants[source]

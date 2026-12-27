"""Optional EEVEE approximation of Open Brush's display-space addition."""

from mathutils import Vector

from .shared.open_brush_materials.brushes import load_brushes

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
        # Keep 0..1 identical to the original curve. Higher values also
        # compensate for additive ribbon faces merged by the mesh importer.
        _drive(mix.inputs[0], root, "min(boost, 1.0)")
        strength = node.inputs['Strength' if node.type == 'EMISSION' else 'Emission Strength']
        if not strength.is_linked:
            _drive(strength, root, f"{strength.default_value} * max(1.0, boost)")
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
            root.id_properties_ui(BOOST).update(min=0., max=MAX_BOOST, default=0.,
                description="Zero restores linear addition. Values above one also multiply emission")
        if source not in variants:
            variants[source] = _boost_material(source, root)
        obj.active_material = variants[source]

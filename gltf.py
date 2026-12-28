"""Gives Open Brush and Tilt Brush sketches their real materials when Blender imports them from glTF.

Blender's glTF importer looks for glTF2ImportUserExtension in add-ons, and calls its methods as it goes.

There are two kinds of files:
- Tilt Brush's, and older ones from Open Brush. They have everything the brushes' shaders need, in extra
  attributes starting with _TB_.
- Newer ones from Open Brush. These only have what's standard in glTF, but some of the brushes' movement has
  already been applied to the shapes. That's called "baked" here.
"""

import bmesh
import bpy
import numpy as np

from .brush_meshes import COLOR_ATTR, _to_linear
from .saved_settings import remember
from .shared.open_brush_materials.brushes import find_brush, is_particle
from .shared.open_brush_materials.build import apply_brush
from .shared.open_brush_materials.glow import add_glow

EXTENSION = "GOOGLE_tilt_brush_material"
BAKED_GENERATOR = "Open Brush UnityGLTF Exporter"
_UNSIGNED_BYTE = 5121


@remember("open_brush_gltf")
class OpenBrushGltfSettings(bpy.types.PropertyGroup):
    use_brushes: bpy.props.BoolProperty(
        name="Brush Materials",
        description="Use the real brush materials for sketches from Open Brush and Tilt Brush",
        default=True,
    )
    use_glow: bpy.props.BoolProperty(
        name="Glow",
        description="Make bright brushes glow, by adding a Glare node to this scene's compositing. "
                    "This affects everything in the scene",
        default=False,
    )


def draw_import(context, layout):
    settings = context.window_manager.open_brush_gltf
    header, body = layout.panel("OPENBRUSH_gltf_import", default_closed=False)
    header.label(text="Open Brush")
    if body:
        body.prop(settings, "use_brushes")
        row = body.row()
        row.enabled = settings.use_brushes
        row.prop(settings, "use_glow")


def _find_material_brush(material):
    """The brush a glTF material stands for, or None if it isn't one."""
    extension = (material.extensions or {}).get(EXTENSION)
    if extension:
        return find_brush(extension.get("guid", "")) or find_brush(material.name or "")
    name = material.name or ""
    return find_brush(name) if name.startswith(("ob-", "material_")) else None


def _to_blender_axes(vectors):
    return np.column_stack([vectors[:, 0], -vectors[:, 2], vectors[:, 1]])


def _flip_v(uvs):
    return np.column_stack([uvs[:, 0], 1 - uvs[:, 1]])


def _remove_backs(mesh):
    """Removes faces that are in the same place as an earlier one.

    Double-sided strokes have a second set facing the other way. Blender shows both sides anyway, and flickers
    if two are in the same place. Vertices stay, because particles rely on their numbers.
    """
    if not mesh.polygons:
        return
    positions = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", positions)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    _, places = np.unique(positions.reshape(-1, 3), axis=0, return_inverse=True)
    faces = np.sort(places.ravel()[corners].reshape(-1, 3), axis=1)
    has_area = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2])
    _, first = np.unique(faces, axis=0, return_index=True)
    is_repeat = np.ones(len(faces), bool)
    is_repeat[first] = False
    unwanted = np.flatnonzero(is_repeat & has_area)
    if len(unwanted):
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[k] for k in unwanted], context='FACES_ONLY')
        bm.to_mesh(mesh)
        bm.free()


class _Reader:
    """Collects the values brushes need from a mesh's primitives, for the same vertices as Blender makes."""

    def __init__(self, brush, baked, unit):
        self.brush, self.baked, self.unit = brush, baked, unit
        self.parts = []

    def add(self, gltf, primitive, extras):
        from io_scene_gltf2.io.imp.gltf2_io_binary import BinaryData

        accessors = gltf.data.accessors
        attributes = {**primitive.attributes, **extras}
        used = slice(None)
        if primitive.indices is not None:
            used = np.unique(BinaryData.decode_accessor(gltf, primitive.indices))

        def read(name):
            index = attributes.get(name)
            return None if index is None else BinaryData.decode_accessor(gltf, index)[used].astype(np.float32)

        part = {}
        colors = read("COLOR_0")
        if colors is not None:
            if colors.shape[1] == 3:
                colors = np.column_stack([colors, np.ones(len(colors))])
            if accessors[attributes["COLOR_0"]].component_type == _UNSIGNED_BYTE:
                # These are display colors, though glTF says they should be linear
                colors[:, :3] = _to_linear(colors[:, :3])
            part[COLOR_ATTR] = colors

        particle = is_particle(self.brush)
        if self.baked:
            second = read("TEXCOORD_1")
            centers = read("NORMAL") if particle else None
        else:
            first, second, centers = read("_TB_UNITY_TEXCOORD_0"), read("_TB_UNITY_TEXCOORD_1"), read("_TB_UNITY_NORMAL")
            if first is not None and first.shape[1] > 2:
                # Particles have an angle here, and other brushes a distance
                part["texcoord0"] = np.column_stack([_flip_v(first), first[:, 2] * (1 if particle else self.unit)])
        if second is not None:
            part["texcoord1"] = (np.column_stack([_flip_v(second), np.zeros(len(second))])
                                 if self.baked or second.shape[1] == 2 else _to_blender_axes(second) * self.unit)
        if centers is not None:
            part["normal_data"] = _to_blender_axes(centers) * self.unit
        self.parts.append(part)

    def write(self, mesh):
        for name in dict.fromkeys(name for part in self.parts for name in part):
            if not all(name in part for part in self.parts):
                continue
            data = np.concatenate([part[name] for part in self.parts])
            if len(data) != len(mesh.vertices):
                print(f"Open Brush Importer: {mesh.name} has {len(mesh.vertices)} vertices but {len(data)} for {name}")
                continue
            is_color = name == COLOR_ATTR
            attribute = mesh.attributes.new(name, 'FLOAT_COLOR' if is_color else 'FLOAT_VECTOR', 'POINT')
            attribute.data.foreach_set("color" if is_color else "vector", data.astype(np.float32).ravel())
        if COLOR_ATTR in mesh.color_attributes:
            # Replaces the one Blender made from the same values
            if "Color" in mesh.color_attributes:
                mesh.color_attributes.remove(mesh.color_attributes["Color"])
            mesh.color_attributes.active_color = mesh.color_attributes[COLOR_ATTR]
            mesh.color_attributes.render_color_index = mesh.color_attributes.find(COLOR_ATTR)


class glTF2ImportUserExtension:
    def __init__(self):
        settings = bpy.context.window_manager.open_brush_gltf
        self.enabled, self.glow = settings.use_brushes, settings.use_glow
        self.start(None)

    def start(self, gltf):
        self.brushes = {}  # {material number: brush}
        self.readers = {}  # {id of glTF mesh: _Reader}
        self.extras = {}   # {id of primitive: attributes hidden from Blender}
        self.meshes = {}   # {Blender mesh: brush}
        self.baked = gltf is not None and BAKED_GENERATOR in (gltf.data.asset.generator or "")

    def gather_import_gltf_before_hook(self, gltf):
        # Used for every file when several are imported together
        self.start(gltf)
        if not self.enabled:
            return
        for i, material in enumerate(gltf.data.materials or []):
            brush = _find_material_brush(material)
            if brush is None:
                continue
            self.brushes[i] = brush
            # Don't load the textures. We have our own, and Tilt Brush's files link to ones that are gone.
            material.normal_texture = material.occlusion_texture = material.emissive_texture = None
            if material.pbr_metallic_roughness is not None:
                material.pbr_metallic_roughness.base_color_texture = None
                material.pbr_metallic_roughness.metallic_roughness_texture = None
            material.extensions = None
        if self.brushes:
            # The brushes' values are for the vertices as they are in the file
            gltf.import_settings['merge_vertices'] = False

    def gather_import_mesh_before_hook(self, pymesh, gltf):
        if not self.brushes:
            return
        for primitive in pymesh.primitives:
            # Blender before 5.1 can't read some of these
            hidden = {name: primitive.attributes.pop(name) for name in list(primitive.attributes) if name.startswith("_TB_")}
            self.extras[id(primitive)] = hidden
        brushes = {self.brushes.get(primitive.material) for primitive in pymesh.primitives}
        triangles = all(primitive.mode in (None, 4) for primitive in pymesh.primitives)
        if len(brushes) == 1 and None not in brushes and triangles:
            unit = 1 / bpy.context.scene.unit_settings.scale_length
            self.readers[id(pymesh)] = _Reader(brushes.pop(), self.baked, unit)

    def gather_import_decode_primitive(self, pymesh, primitive, skin, gltf):
        reader = self.readers.get(id(pymesh))
        if reader is not None:
            reader.add(gltf, primitive, self.extras.get(id(primitive), {}))

    def gather_import_mesh_after_hook(self, pymesh, mesh, gltf):
        reader = self.readers.pop(id(pymesh), None)
        if reader is not None:
            reader.write(mesh)
            _remove_backs(mesh)
            self.meshes[mesh] = reader.brush

    def gather_import_node_after_hook(self, vnode, gltf_node, ob, gltf):
        brush = self.meshes.get(ob.data) if ob is not None and ob.type == 'MESH' else None
        if brush is not None:
            apply_brush(ob, brush, self.baked)

    def gather_import_scene_after_animation_hook(self, gltf_scene, scene, gltf):
        if not self.meshes:
            return
        for i in self.brushes:
            # What Blender made before we replaced it
            for name in gltf.data.materials[i].blender_material.values():
                material = bpy.data.materials.get(name)
                if material is not None and not material.users:
                    bpy.data.materials.remove(material)
        if self.glow:
            add_glow(scene)

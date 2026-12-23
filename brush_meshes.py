"""Creates meshes with Open Brush's real brush shapes from a sketch.

The shapes come from the Open Brush Render Engine add-on
(https://github.com/n1ckfg/open_brush_blender), which has to be enabled.
"""

import importlib

import bpy
import numpy as np

from . import quill_brushes
from .shared.brush_mappings import get_brush_mapping
from .shared.brush_sizes import UNITS_TO_METERS

RENDER_ENGINE = 'OPENBRUSH'
COLOR_ATTR = "Col"
FALLBACK_BRUSH = "2d35bcf0-e4d8-452c-97b1-3311be063130"  # Flat

# Open Brush is Y up and left-handed, so swap Y and Z
_SWAP = [0, 2, 1]


def find_render_engine_package():
    """Name of the enabled Open Brush Render Engine add-on's Python package, or None."""
    for cls in bpy.types.RenderEngine.__subclasses__():
        if getattr(cls, 'bl_idname', None) == RENDER_ENGINE:
            return cls.__module__.rpartition('.')[0]
    return None


class BrushLibrary:
    """Runs the render engine add-on's port of Open Brush's brushes."""

    def __init__(self, package):
        def load(name):
            return importlib.import_module(f"{package}.openbrush.{name}")

        self._math = load("math3d")
        self._stroke = load("stroke")
        self._canvas = load("canvas")
        self._catalog = load("catalog").BrushCatalog
        self._drawable = load("brushes").STROKE_BRUSH_CLASSES

    def find(self, guid):
        """The brush's description, or None if the add-on doesn't have it."""
        brush = self._catalog.get_brush(guid) if guid else None
        return brush if brush is not None and brush.prefab_class in self._drawable else None

    def build(self, stroke, brush):
        """Returns the add-on's MeshData in layer space, or None if there's nothing to see."""
        math3d, module = self._math, self._stroke
        points = [
            module.ControlPoint(math3d.Vec3(*position), math3d.Quat(*(orientation if any(orientation) else (0, 0, 0, 1))),
                                pressure, timestamp)
            for position, orientation, pressure, timestamp in zip(
                stroke.positions.tolist(), stroke.orientations.tolist(), stroke.pressures.tolist(),
                stroke.timestamps.tolist())
        ]
        canvas = self._canvas.Canvas()
        line = module.Stroke()
        line.m_IntendedCanvas = canvas
        line.m_BrushGuid = brush.brush_guid
        line.m_BrushSize = stroke.size
        line.m_BrushScale = stroke.scale
        line.m_Color = math3d.Color(*stroke.color)
        line.m_Seed = stroke.seed
        line.m_ControlPoints = points
        line.m_ControlPointsToDrop = [False] * len(points)
        try:
            mesh = self._canvas.Pointer(canvas).RecreateLineFromMemory(line)
        except (ArithmeticError, AssertionError, LookupError, ValueError) as e:
            # One awkward stroke shouldn't lose the whole sketch
            print(f"Open Brush Importer: {brush.durable_name} couldn't draw a stroke with {len(points)} points: {e!r}")
            return None
        return mesh if mesh is not None and mesh.num_verts and mesh.num_tris else None


def _nearest_point_colors(vertices, stroke) -> np.ndarray:
    """The color of the control point closest to each vertex."""
    nearest = np.empty(len(vertices), dtype=int)
    step = max(1, 4_000_000 // len(stroke.positions))
    for start in range(0, len(vertices), step):
        part = vertices[start:start + step]
        distances = ((part ** 2).sum(1)[:, None] - 2 * part @ stroke.positions.T + (stroke.positions ** 2).sum(1))
        nearest[start:start + step] = distances.argmin(1)
    return stroke.colors[nearest]


def _to_linear(srgb) -> np.ndarray:
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


class _MeshBuilder:
    """Collects the strokes made with one brush on one layer."""

    def __init__(self, layer):
        self.layer = layer
        self.vertex_count = 0
        self.stroke_count = 0
        self.vertices, self.triangles, self.strokes, self.colors, self.uvs, self.normals = [], [], [], [], [], []
        self.extras = {}  # name: list of arrays

    def _direction(self, vectors) -> np.ndarray:
        return (np.asarray(vectors, dtype=float) @ self.layer.rotation.T)[:, _SWAP]

    def _position(self, points) -> np.ndarray:
        return self.layer.apply(points)[:, _SWAP] * UNITS_TO_METERS

    def _convert(self, data, semantic) -> np.ndarray:
        """Brushes keep more than texture coordinates in some of these, for their shaders."""
        data = np.array(data, dtype=float)
        length = self.layer.scale * UNITS_TO_METERS
        if semantic == "Position":
            data[:, :3] = self._position(data[:, :3])
        elif semantic == "Vector":
            data[:, :3] = self._direction(data[:, :3]) * length
        elif semantic == "UnitlessVector":
            data[:, :3] = self._direction(data[:, :3])
        elif semantic == "XyIsUvZIsDistance":
            data[:, 2] *= length
        return data

    def _add(self, vertices, triangles, colors, uvs, normals, extras):
        self.vertices.append(self._position(vertices))
        # Swapping axes mirrors the mesh, and Unity's triangles are clockwise. These cancel
        # out for positions but not for which way a triangle faces, so turn them around.
        self.triangles.append(np.asarray(triangles)[:, _SWAP] + self.vertex_count)
        self.strokes.append(np.full(len(triangles), self.stroke_count))
        self.colors.append(np.column_stack([_to_linear(colors[:, :3]), colors[:, 3]]))
        self.uvs.append(uvs)
        self.normals.append(normals)
        for name, data in extras.items():
            self.extras.setdefault(name, []).append(data)
        self.vertex_count += len(vertices)
        self.stroke_count += 1

    def add_quill(self, stroke):
        vertices, normals, triangles, uvs, colors = quill_brushes.build(stroke)
        self._add(vertices, triangles, colors, uvs, self._direction(normals), {})

    def add_mesh_data(self, mesh, stroke):
        count = mesh.num_verts
        layout = mesh.layout
        colors = np.ones((count, 4)) if mesh.colors is None else np.array(mesh.colors, dtype=float) / 255
        if stroke.has_point_colors:
            colors[:, :3] = _nearest_point_colors(np.asarray(mesh.vertices, dtype=float), stroke)

        extras, uvs = {}, np.zeros((count, 2))
        for i, data in enumerate((mesh.uv0, mesh.uv1, mesh.uv2)):
            if data is None:
                continue
            semantic = layout.get_texcoord_info(i).semantic.name
            if i == 0 and semantic in ("XyIsUv", "XyIsUvZIsDistance", "Unspecified"):
                uvs = np.asarray(data)[:, :2]
            if i > 0 or data.shape[1] > 2:
                extras[f"texcoord{i}"] = self._convert(data, semantic)
        normals = None
        if mesh.normals is not None:
            if layout.normalSemantic.name in ("Unspecified", "UnitlessVector"):
                normals = self._direction(mesh.normals)
            else:
                extras["normal_data"] = self._convert(mesh.normals, layout.normalSemantic.name)
        if mesh.tangents is not None:
            extras["tangent"] = self._convert(mesh.tangents, "UnitlessVector")
        self._add(mesh.vertices, mesh.triangles, colors, uvs, normals, extras)

    def _kept_triangles(self, vertices, triangles):
        """Leaves out triangles with no area, and the backs of double-sided strokes.

        Open Brush gives those a second set of triangles in the same place, facing the other way.
        Blender shows both sides anyway, and flickers if two are in the same place.
        """
        strokes = np.concatenate(self.strokes)
        corners = np.ascontiguousarray(vertices, dtype=np.float32) + 0.0  # Turns -0 into 0
        _, ids = np.unique(corners.view(np.dtype((np.void, 12))).ravel(), return_inverse=True)
        keys = np.sort(ids.ravel()[triangles], axis=1)
        has_area = (keys[:, 0] != keys[:, 1]) & (keys[:, 1] != keys[:, 2])
        keys = np.ascontiguousarray(np.column_stack([strokes, keys]))
        _, first, groups = np.unique(keys.view(np.dtype((np.void, keys.shape[1] * keys.itemsize))).ravel(),
                                     return_index=True, return_inverse=True)
        is_first = first[groups.ravel()] == np.arange(len(triangles))
        return has_area & is_first

    def create_mesh(self, name) -> bpy.types.Mesh:
        vertices = np.concatenate(self.vertices)
        triangles = np.concatenate(self.triangles)
        colors = np.concatenate(self.colors)
        triangles = triangles[self._kept_triangles(vertices, triangles)]
        used, triangles = np.unique(triangles, return_inverse=True)
        triangles = triangles.reshape(-1, 3)

        mesh = bpy.data.meshes.new(name)
        if not len(triangles):
            return mesh
        mesh.vertices.add(len(used))
        mesh.vertices.foreach_set("co", vertices[used].astype(np.float32).ravel())
        mesh.loops.add(triangles.size)
        mesh.loops.foreach_set("vertex_index", triangles.astype(np.int32).ravel())
        mesh.polygons.add(len(triangles))
        mesh.polygons.foreach_set("loop_start", np.arange(0, triangles.size, 3, dtype=np.int32))
        mesh.update(calc_edges=True)

        uvs = np.concatenate(self.uvs)[used][triangles.ravel()]
        mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", uvs.astype(np.float32).ravel())
        color_attribute = mesh.color_attributes.new(name=COLOR_ATTR, type='FLOAT_COLOR', domain='POINT')
        color_attribute.data.foreach_set("color", colors[used].astype(np.float32).ravel())
        types = {2: ('FLOAT2', "vector"), 3: ('FLOAT_VECTOR', "vector"), 4: ('FLOAT_COLOR', "color")}
        for attribute, parts in self.extras.items():
            data = np.concatenate(parts)[used]
            data_type, field = types[data.shape[1]]
            mesh.attributes.new(attribute, data_type, 'POINT').data.foreach_set(field, data.astype(np.float32).ravel())
        mesh.color_attributes.active_color = mesh.color_attributes[COLOR_ATTR]
        if all(n is not None for n in self.normals):
            mesh.normals_split_custom_set_from_vertices(np.concatenate(self.normals)[used].astype(np.float32))
        return mesh


def _get_or_create_material(brush_name, guid) -> bpy.types.Material:
    """A plain material showing the stroke colors, glowing if the brush ignores lights in Open Brush."""
    name = f"OpenBrush_{brush_name}"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next(node for node in nodes if node.type == 'BSDF_PRINCIPLED')
    color = nodes.new('ShaderNodeVertexColor')
    color.layer_name = COLOR_ATTR
    color.location = (bsdf.location.x - 250, bsdf.location.y)
    mapping = get_brush_mapping(guid)
    if guid not in quill_brushes.NAMES and (mapping.is_lit or mapping.name == "Default"):
        links.new(color.outputs['Color'], bsdf.inputs['Base Color'])
    else:
        bsdf.inputs['Base Color'].default_value = (0, 0, 0, 1)
        bsdf.inputs['Specular IOR Level'].default_value = 0
        links.new(color.outputs['Color'], bsdf.inputs['Emission Color'])
        bsdf.inputs['Emission Strength'].default_value = max(1.0, mapping.emission_strength)
    return mat


def _describe(library, guid):
    """Returns (brush to draw with or None for a Quill brush, name, whether it's a substitute)."""
    if guid in quill_brushes.NAMES:
        return None, quill_brushes.NAMES[guid], False
    brush = library.find(guid)
    if brush is not None:
        return brush, brush.durable_name, False
    return library.find(FALLBACK_BRUSH), "Unknown", True


def create_meshes(context, name, layers, library):
    """Creates an empty with a mesh for each brush on each layer, in a collection for each layer.

    Returns (the empty, number of strokes that made nothing visible, number drawn with a substitute brush).
    """
    empty_count = substitute_count = done = 0
    total = max(1, sum(len(layer.strokes) for layer in layers))
    built = []
    context.window_manager.progress_begin(0, 100)
    try:
        for layer in layers:
            builders = {}
            for stroke in layer.strokes:
                brush, brush_name, substitute = _describe(library, stroke.brush_guid)
                builder, _ = builders.setdefault(brush_name, (_MeshBuilder(layer), stroke.brush_guid))
                if brush is None:
                    builder.add_quill(stroke)
                else:
                    mesh_data = library.build(stroke, brush)
                    if mesh_data is None:
                        empty_count += 1
                    else:
                        builder.add_mesh_data(mesh_data, stroke)
                        substitute_count += substitute
                done += 1
                context.window_manager.progress_update(100 * done // total)
            built.append((layer, builders))
    finally:
        context.window_manager.progress_end()

    root = bpy.data.objects.new(name, None)
    collection = bpy.data.collections.new(name)
    context.collection.children.link(collection)
    collection.objects.link(root)
    for layer, builders in built:
        layer_collection = bpy.data.collections.new(layer.name)
        collection.children.link(layer_collection)
        layer_collection.hide_viewport = layer_collection.hide_render = not layer.visible
        for brush_name, (builder, guid) in builders.items():
            if not builder.vertex_count:
                continue
            mesh = builder.create_mesh(brush_name)
            mesh.materials.append(_get_or_create_material(brush_name, guid))
            ob = bpy.data.objects.new(brush_name, mesh)
            ob.parent = root
            layer_collection.objects.link(ob)
    return root, empty_count, substitute_count

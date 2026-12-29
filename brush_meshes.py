"""Creates meshes with Open Brush's real brush shapes from a sketch.

The shapes come from the Open Brush Render Engine add-on
(https://github.com/andybak/open_brush_blender), which has to be enabled.
"""

import contextlib
import gc
import importlib

import bpy
import numpy as np

from . import parallel_strokes, quill_brushes
from .playback import set_frames
from .brush_sizes import UNITS_TO_METERS
from .open_brush_materials.build import apply_brush

RENDER_ENGINE = 'OPENBRUSH'
COLOR_ATTR = "Col"
WAITING = object()
FALLBACK_BRUSH = "2d35bcf0-e4d8-452c-97b1-3311be063130"  # Flat

# Open Brush is Y up and left-handed, so swap Y and Z
_SWAP = [0, 2, 1]


def find_render_engine_package():
    """Name of the enabled Open Brush Render Engine add-on's Python package, or None."""
    for cls in bpy.types.RenderEngine.__subclasses__():
        # Python can keep the class after the add-on is disabled
        if getattr(cls, 'bl_idname', None) == RENDER_ENGINE and cls.is_registered:
            return cls.__module__.rpartition('.')[0]
    return None


class BrushLibrary:
    """Runs the render engine add-on's port of Open Brush's brushes."""

    def __init__(self, package):
        def load(name):
            return importlib.import_module(f"{package}.openbrush.{name}")

        self._package = package
        self._replay = load("replay").replay_stroke
        self._catalog = load("catalog").BrushCatalog
        self._drawable = load("brushes").STROKE_BRUSH_CLASSES

    def find(self, guid):
        """The brush's description, or None if the add-on doesn't have it."""
        brush = self._catalog.get_brush(guid) if guid else None
        # Match SaveLoadScript.GetForceSupersededBy. Sketches store older IDs
        # for compatibility, including single-sided versions of ribbon brushes.
        while brush and brush.superseded_by:
            newer = self._catalog.get_brush(brush.superseded_by)
            if not newer or not newer.m_LooksIdentical or newer.prefab_class not in self._drawable:
                break
            brush = newer
        return brush if brush is not None and brush.prefab_class in self._drawable else None

    @staticmethod
    def _job(stroke, brush):
        return brush.brush_guid, (
            stroke.positions.tolist(), stroke.orientations.tolist(),
            stroke.pressures.tolist(), stroke.timestamps.tolist(),
        ), dict(
            size=stroke.size, scale=stroke.scale, color=stroke.color, seed=stroke.seed,
            point_colors=stroke.colors if stroke.has_point_colors else None,
        )

    def build(self, stroke, brush):
        """Returns the add-on's MeshData in layer space, or None if there's nothing to see."""
        _, args, options = self._job(stroke, brush)
        # Building a stroke makes so many small objects that Python would stop to look for unused ones
        # over and over. Waiting until each stroke is finished is faster, and still frees its memory.
        collecting = gc.isenabled()
        gc.disable()
        try:
            return self._replay(brush, *args, **options)
        except (ArithmeticError, AssertionError, LookupError, ValueError) as e:
            self._report(stroke, brush, repr(e))
            return None
        finally:
            if collecting:
                gc.enable()

    def build_all(self, strokes):
        """Yields each (stroke, brush)'s MeshData or None in order, using several CPU cores for big sketches.

        Also yields WAITING now and then if the next one isn't ready, so that Blender can stay responsive.
        """
        pool = parallel_strokes.start(self._package, [self._job(*item) for item in strokes])
        if pool is None:
            for item in strokes:
                yield self.build(*item)
            return
        try:
            for i, (stroke, brush) in enumerate(strokes):
                while not pool.wait(i, timeout=0.05):
                    yield WAITING
                built, mesh = pool.take(i)
                if not built:
                    mesh = self.build(stroke, brush)
                elif isinstance(mesh, str):
                    self._report(stroke, brush, mesh)
                    mesh = None
                yield mesh
        finally:
            pool.close()

    @staticmethod
    def _report(stroke, brush, error):
        # One awkward stroke shouldn't lose the whole sketch
        print(f"Open Brush: {brush.durable_name} couldn't draw a stroke with {len(stroke.positions)} points: {error}")


def _to_linear(srgb) -> np.ndarray:
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


class _MeshBuilder:
    """Collects the strokes made with one brush on one layer."""

    def __init__(self, layer, timing):
        self.timing = timing
        self.frames = []
        self.layer = layer
        self.vertex_count = 0
        self.stroke_count = 0
        self.vertices, self.triangles, self.strokes, self.colors, self.uvs, self.normals = [], [], [], [], [], []
        self.extras = {}
        self.semantics = {}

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
        if self.timing:
            self.frames.append(np.repeat(self.timing.frames(stroke), len(vertices) // len(stroke.positions)))
        self._add(vertices, triangles, colors, uvs, self._direction(normals), {})

    def add_mesh_data(self, mesh, stroke):
        if self.timing:
            self.frames.append(self.timing.mesh_frames(stroke, mesh.vertices))
        count = mesh.num_verts
        layout = mesh.layout
        colors = np.ones((count, 4)) if mesh.colors is None else np.array(mesh.colors, dtype=float)
        if mesh.colors is not None and mesh.colors.dtype == np.uint8:
            colors /= 255

        extras, uvs = {}, np.zeros((count, 2))
        for i, data in enumerate((mesh.uv0, mesh.uv1, mesh.uv2)):
            if data is None:
                continue
            semantic = layout.get_texcoord_info(i).semantic.name
            if i == 0 and semantic in ("XyIsUv", "XyIsUvZIsDistance", "Unspecified"):
                uvs = np.asarray(data)[:, :2]
            self.semantics[f"texcoord{i}"] = semantic
            if i > 0 or data.shape[1] > 2:
                extras[f"texcoord{i}"] = self._convert(data, semantic)
        normals = None
        if mesh.normals is not None:
            if layout.normalSemantic.name in ("Unspecified", "UnitlessVector"):
                normals = self._direction(mesh.normals)
            else:
                self.semantics["normal_data"] = layout.normalSemantic.name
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

    def create_mesh(self, name, keep_backfaces=False) -> bpy.types.Mesh:
        vertices = np.concatenate(self.vertices)
        triangles = np.concatenate(self.triangles)
        colors = np.concatenate(self.colors)
        if not keep_backfaces:
            triangles = triangles[self._kept_triangles(vertices, triangles)]
        else:
            # WGSL shaders cull by winding and use both sets of brush normals.
            # Keep coincident front/back faces, dropping only collapsed indices.
            a, b, c = triangles.T
            triangles = triangles[(a != b) & (a != c) & (b != c)]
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
        if self.timing:
            set_frames(mesh, np.concatenate(self.frames)[used])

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


def _describe(library, guid):
    """Returns (brush to draw with or None for a Quill brush, name, whether it's a substitute)."""
    if guid in quill_brushes.NAMES:
        return None, quill_brushes.NAMES[guid], False
    brush = library.find(guid)
    if brush is not None:
        return brush, brush.durable_name, False
    return library.find(FALLBACK_BRUSH), "Unknown", True


def create_meshes(context, name, layers, library, timing=None, open_brush=False, *, target=None, live=False, additive_boost=None):
    """Creates an empty with a mesh for each brush on each layer, in a collection for each layer.

    Yields progress from 0 to 1. Nothing is added to the file until every stroke is built,
    so it's safe to stop early.

    Returns (the empty, number of strokes that made nothing visible, number drawn with a substitute brush).
    """
    empty_count = substitute_count = done = 0
    total = max(1, sum(len(layer.strokes) for layer in layers))
    built = []
    brushes = {guid: _describe(library, guid) for guid in {s.brush_guid for layer in layers for s in layer.strokes}}
    meshes = library.build_all([(stroke, brushes[stroke.brush_guid][0]) for layer in layers for stroke in layer.strokes
                                if brushes[stroke.brush_guid][0] is not None])
    with contextlib.closing(meshes):  # Stops any background work if the import is cancelled
        for layer in layers:
            builders = {}
            for stroke in layer.strokes:
                brush, brush_name, substitute = brushes[stroke.brush_guid]
                guid = brush.brush_guid if brush and not substitute else stroke.brush_guid
                builder, _ = builders.setdefault(brush_name, (_MeshBuilder(layer, timing), guid))
                if brush is None:
                    builder.add_quill(stroke)
                else:
                    while (mesh_data := next(meshes)) is WAITING:
                        yield done / total
                    if mesh_data is None:
                        empty_count += 1
                    else:
                        builder.add_mesh_data(mesh_data, stroke)
                        substitute_count += substitute
                done += 1
                yield done / total
            built.append((layer, builders))

    root = target
    if root is None:
        root = bpy.data.objects.new(name, None)
        collection = bpy.data.collections.new(name)
        context.collection.children.link(collection)
        collection.objects.link(root)
    else:
        collection = root.users_collection[0]
    double_sided = {}
    created = []
    for layer, builders in built:
        layer_collection = collection
        if not live:
            layer_collection = bpy.data.collections.new(layer.name)
            collection.children.link(layer_collection)
            layer_collection.hide_viewport = layer_collection.hide_render = not layer.visible
        for brush_name, (builder, guid) in builders.items():
            if not builder.vertex_count:
                continue
            mesh = builder.create_mesh(brush_name, keep_backfaces=open_brush)
            ob = bpy.data.objects.new(brush_name, mesh)
            if timing:
                timing.add_modifier(ob)
            if not apply_brush(ob, guid):
                apply_brush(ob, FALLBACK_BRUSH)
            # .tilt keeps the original Unity shader, whose Cull Off can differ
            # from the exported glTF material (notably MatteHull). Keep the
            # override local to this import so existing glTF objects are untouched.
            brush = library.find(guid)
            material = ob.active_material
            if (brush and brush.shader_name in {"Brush/DiffuseDoubleSided", "Brush/StandardDoubleSided"}
                    and material and material.use_backface_culling):
                if material not in double_sided:
                    variant = material.copy()
                    variant.name = material.name + " (.tilt)"
                    variant.pop("open_brush", None)  # exclude from the shared material lookup
                    variant.use_backface_culling = False
                    double_sided[material] = variant
                ob.active_material = double_sided[material]
            # wgpu uses the indexed vertices and shader inputs directly. Running
            # Blender's matching motion modifier too would animate the brush twice.
            mesh["open_brush_guid"] = FALLBACK_BRUSH if brush_name == "Unknown" else guid or FALLBACK_BRUSH
            mesh["open_brush_semantics"] = builder.semantics
            if open_brush:
                for mod in ob.modifiers:
                    if mod.type == 'NODES' and mod.node_group and mod.node_group.get("open_brush_motion"):
                        mod.show_render = mod.show_viewport = False
            ob.parent = root
            layer_collection.objects.link(ob)
            created.append(ob)
    if additive_boost is not None and not open_brush:
        from .additive import boost_additive
        boost_additive(root, additive_boost, library, created, live)
    return root, empty_count, substitute_count

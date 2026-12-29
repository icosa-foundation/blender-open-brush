"""Run with: blender -b --factory-startup --python-exit-code 1 -P tests/test_import.py"""

import importlib.util
import json
import math
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True

def load_addon(name, folder):
    spec = importlib.util.spec_from_file_location(name, folder / "__init__.py", submodule_search_locations=[str(folder)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


addon = load_addon("open_brush_importer", ROOT)
ENGINE = ROOT.parent / "open_brush_blender"  # https://github.com/n1ckfg/open_brush_blender

INK = "f5c336cf-5108-4b40-ade9-c687504385ab"     # width changes with pressure
RIBBON = "c4f8b3e2-9d1a-5e7f-4c3b-8a6d2f9e1c7b"  # A Quill brush
OIL_PAINT = "f72ec0e7-a844-4e38-82e3-140c44772699"
UNKNOWN = "00000000-0000-0000-0000-000000000001"
ELECTRICITY = "f6e85de3-6dcc-4e7f-87fd-cee8c3d25d51"
PETAL = "e0abbc80-0f80-e854-4970-8924a0863dcc"   # width doesn't
R = math.sqrt(0.5)
IDENTITY = (0, 0, 0, 1)


def stroke(brush, points, color=(1, 0, 0, 1), size=1.0, scale=None, layer=None, colors=None):
    """points: (position, orientation, pressure)"""
    mask, ext = 0, b""
    if scale is not None:
        mask |= 0x2
        ext += struct.pack("<f", scale)
    if layer is not None:
        mask |= 0x10
        ext += struct.pack("<I", layer)
    if colors is not None:
        mode, values = colors
        present = sum(1 << i for i, c in enumerate(values) if c)
        blob = struct.pack("<Ii", mode, len(values)) + present.to_bytes((len(values) + 7) // 8, "little") + b"".join(
            bytes(c) for c in values if c)
        mask |= 0x10000
        ext += struct.pack("<I", len(blob)) + blob
    data = struct.pack("<i4ffII", brush, *color, size, mask, 3) + ext + struct.pack("<i", len(points))
    for i, (position, orientation, pressure) in enumerate(points):
        data += struct.pack("<8fI", *position, *orientation, pressure, i * 10)
    return data


def write_tilt(path, strokes, layers=None, lights=None, **extra):
    metadata = {"BrushIndex": [INK, PETAL, RIBBON, OIL_PAINT, UNKNOWN, ELECTRICITY], "EnvironmentPreset": INK}
    metadata.update(extra)
    if lights is not None:
        metadata["Lights"] = lights
    if layers is not None:
        metadata["Layers"] = layers
    with open(path, "wb") as f:
        f.write(struct.pack("<4sHHII", b"tilT", 16, 1, 0, 0))
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("metadata.json", json.dumps(metadata))
            z.writestr("data.sketch", struct.pack("<3IIi", 3312887245, 6, 0, 0, len(strokes)) + b"".join(strokes))


def line(orientation=IDENTITY, count=3):
    return [((i, 2, 3), orientation, 0.5) for i in range(count)]


class ImportTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()

    @classmethod
    def tearDownClass(cls):
        addon.unregister()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = str(Path(self.dir.name) / "My Sketch.tilt")

    def load(self, *args, import_as='GREASE_PENCIL', **kwargs):
        write_tilt(self.path, *args, **kwargs)
        self.assertEqual(bpy.ops.import_scene.tilt(filepath=self.path, import_as=import_as), {'FINISHED'})
        return bpy.context.object

    def assertVector(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=5)


class GreasePencilImportTest(ImportTestCase):
    def drawing(self, ob, layer=0):
        return ob.data.layers[layer].frames[0].drawing

    def test_replay_attributes(self):
        drawing = self.drawing(self.load([stroke(0, line(), size=0.75, scale=2)]))
        def values(name):
            return [v.value for v in drawing.attributes["open_brush_" + name].data]
        self.assertEqual(values("pressure"), [0.5] * 3)
        self.assertEqual(values("time_ms"), [0, 10, 20])
        self.assertEqual(values("size"), [0.75])
        self.assertEqual(values("scale"), [2])
        self.assertEqual(values("seed"), [0])
        self.assertEqual(values("radius"), [v.value for v in drawing.attributes["radius"].data])

    def test_model_instances_and_missing_files(self):
        models = Path(self.dir.name) / "Models"
        models.mkdir()
        (models / "test.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        xf = [[1, 2, 3], IDENTITY, 2]
        write_tilt(self.path, [], ModelIndex=[
            {"FilePath": "test.obj", "RawTransforms": [xf, xf]},
            {"FilePath": "../outside.obj", "RawTransforms": [xf]}])
        result = addon.import_tilt(bpy.context, self.path, media_library=self.dir.name)
        self.assertEqual(result.missing, ("../outside.obj",))
        a, b = [o for o in result.object.children if o.instance_collection]
        self.assertEqual(a.instance_collection, b.instance_collection)
        self.assertEqual(len(a.instance_collection.objects), 1)
        self.assertVector(a.location, (0.1, 0.3, 0.2))
        self.assertVector(a.scale, (2, 2, 2))
        self.assertEqual(len(result.object.children), 3)
        off = addon.import_tilt(bpy.context, self.path, use_models=False)
        self.assertFalse(off.object.children)

    def test_image_planes(self):
        folder = Path(self.dir.name) / "Images"
        folder.mkdir()
        image = bpy.data.images.new("Reference", width=4, height=2)
        image.filepath_raw = str(folder / 'ref.png')
        image.file_format = 'PNG'
        image.save()
        xf = [[2, 3, 4], IDENTITY, 3]
        write_tilt(self.path, [], ImageIndex=[
            {"FileName": "ref.png", "Transforms": [xf, xf], "Opacities": [0.4, 0.4]},
            {"FilePath": "gone.jpg", "Transforms": [xf]}])
        result = addon.import_tilt(bpy.context, self.path, media_library=self.dir.name)
        self.assertEqual(result.missing, ("gone.jpg",))
        a, b = [o for o in result.object.children if o.type == 'MESH']
        self.assertEqual(a.data, b.data)
        self.assertVector(a.data.vertices[2].co, (0.1, 0, 0.05))
        self.assertVector(a.location, (0.2, 0.4, 0.3))
        self.assertVector(a.data.uv_layers.active.data[2].uv, (1, 1))
        alpha = next(n for n in a.data.materials[0].node_tree.nodes if n.type == 'MATH')
        self.assertAlmostEqual(alpha.inputs[1].default_value, 0.4)

    def test_editable_text(self):
        from mathutils import Vector
        entry = {"Transform": [[1, 2, 3], IDENTITY, 2], "Text": "Hello café",
                 "FillColor": [1, 0.5, 0, 1], "Font": "UnknownFont", "ExtrudeDepth": 0.2}
        root = self.load([], TextWidgets=[entry])
        text, = root.children
        self.assertEqual(text.type, 'FONT')
        self.assertEqual(text.data.body, entry["Text"])
        self.assertEqual(text["open_brush_font"], "UnknownFont")
        self.assertVector(text.location, (0.1, 0.3, 0.2))
        self.assertVector(text.rotation_euler.to_matrix() @ Vector((0, 0, 1)), (0, -1, 0))
        self.assertAlmostEqual(text.data.extrude, 0.01)
        self.assertVector(text.data.materials[0].diffuse_color, (1, 0.214041, 0, 1))

    def test_camera_paths(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, 'camera', scene.camera)
        self.addCleanup(setattr, scene, 'frame_end', scene.frame_end)
        self.addCleanup(scene.frame_set, scene.frame_current)
        scene.frame_end = scene.frame_start + 1
        xf = [[0, 0, 0], IDENTITY, 1]
        path = {"PathKnots": [{"Xf": xf}, {"Xf": [[4, 0, 0], IDENTITY, 1]}],
                "RotationKnots": [{"Xf": xf, "PathTValue": 0}, {"Xf": xf, "PathTValue": 1}],
                "SpeedKnots": [{"Speed": 20 * 1.95 / 99.95, "PathTValue": 0}],
                "FovKnots": [{"Fov": 1, "PathTValue": 0}, {"Fov": 3, "PathTValue": 1}]}
        write_tilt(self.path, [], CameraPaths=[{}, path, path],
                   SceneTransformInRoomSpace=[[2, 0, 0], IDENTITY, 2])
        bpy.ops.import_scene.tilt(filepath=self.path, use_paths=True)
        self.assertEqual(len(bpy.context.object.children), 2)
        camera = scene.camera
        scene.frame_set(scene.frame_start)
        self.assertVector(camera.location, (-0.1, 0, 0))
        self.assertAlmostEqual(math.degrees(camera.data.angle_y), 36, places=4)
        scene.frame_set(scene.frame_start + scene.render.fps // 2)
        self.assertAlmostEqual(camera.location.x, 0, places=4)
        scene.frame_set(scene.frame_start + scene.render.fps)
        self.assertVector(camera.location, (0.1, 0, 0))
        self.assertAlmostEqual(math.degrees(camera.data.angle_y), 88, places=4)
        self.assertGreaterEqual(scene.frame_end, scene.frame_current)

    def test_brush_scale_is_distinct_from_width(self):
        ob = self.load([stroke(0, line(), size=0.8, scale=10), stroke(0, line(), size=8)],
                       layers=[{"Transform": [[0, 0, 0], IDENTITY, 2]}])
        drawing = self.drawing(ob)
        scales = drawing.attributes["open_brush_scale"]
        self.assertEqual(scales.domain, 'CURVE')
        self.assertEqual([v.value for v in scales.data], [20, 2])
        a, b = drawing.strokes
        self.assertAlmostEqual(a.points[0].radius, b.points[0].radius, places=6)

    def test_position_and_width(self):
        ob = self.load([stroke(0, line(), size=2, scale=0.5), stroke(1, line(), size=2)])
        self.assertTrue(ob.name.startswith("My Sketch"))
        self.assertEqual(ob.data.stroke_depth_order, '3D')
        ink, petal = self.drawing(ob).strokes
        self.assertVector(ink.points[1].position, (0.1, 0.3, 0.2))
        self.assertAlmostEqual(ink.points[0].radius, 0.025, places=6)   # 1 unit wide, half pressure
        self.assertAlmostEqual(petal.points[0].radius, 0.1, places=6)   # 2 units wide, ignores pressure
        self.assertEqual([ob.data.materials[s.material_index].name for s in (ink, petal)],
                         ["OpenBrushGP_Ink", "OpenBrushGP_Petal"])

    def test_orientation(self):
        ob = self.load([stroke(0, line()), stroke(0, line((R, 0, 0, R)))])
        attributes = self.drawing(ob).attributes
        normals, ups = attributes["stroke_normal"].data, attributes["stroke_up"].data
        self.assertVector(normals[0].vector, (0, 1, 0))
        self.assertVector(ups[0].vector, (0, 0, 1))
        # Pitched down 90 degrees
        self.assertVector(normals[3].vector, (0, 0, -1))
        self.assertVector(ups[3].vector, (0, 1, 0))

    def test_layers(self):
        ob = self.load(
            [stroke(0, line(), layer=0), stroke(0, line(), layer=1), stroke(0, line(), layer=2)],
            layers=[
                {"Name": "Base", "Visible": True, "Transform": [[0, 0, 0], [0, 0, 0, 1], 0]},
                # Moved up 10, turned 90 degrees about Y, doubled
                {"Name": "Moved", "Visible": False, "Transform": [[0, 10, 0], [0, R, 0, R], 2]},
            ])
        self.assertEqual([(l.name, l.hide) for l in ob.data.layers],
                         [("Base", False), ("Moved", True), ("Layer 2", False)])
        base, moved = (self.drawing(ob, i) for i in (0, 1))
        self.assertVector(base.strokes[0].points[1].position, (0.1, 0.3, 0.2))
        self.assertVector(moved.strokes[0].points[1].position, (0.6, -0.2, 1.4))
        self.assertAlmostEqual(moved.strokes[0].points[0].radius, 2 * base.strokes[0].points[0].radius, places=6)
        self.assertVector(moved.attributes["stroke_normal"].data[0].vector, (1, 0, 0))

    def test_colors(self):
        half = (0.5, 0.5, 0.5, 1)
        override = [(255, 0, 0, 255), None, (0, 0, 255, 255)]
        ob = self.load([stroke(0, line(), color=half)] +
                       [stroke(0, line(), color=half, colors=(mode, override)) for mode in range(4)])
        plain, none, replace, multiply, add = (
            [tuple(round(c, 3) for c in p.vertex_color) for p in s.points] for s in self.drawing(ob).strokes)
        grey = (0.214, 0.214, 0.214, 1)
        self.assertEqual(plain, [grey] * 3)
        self.assertEqual(none, [grey] * 3)
        self.assertEqual(replace, [(1, 0, 0, 1), grey, (0, 0, 1, 1)])
        self.assertEqual(multiply, [(0.214, 0, 0, 1), grey, (0, 0, 0.214, 1)])
        self.assertEqual(add, [(1, 0.214, 0.214, 1), grey, (0.214, 0.214, 1, 1)])

    def test_soft_brush_keeps_its_color(self):
        smoke = "70d79cca-b159-4f35-990c-f02193947fe8"  # Drawn at 0.6 opacity
        ob = self.load([stroke(0, line())], BrushIndex=[smoke])
        for point in self.drawing(ob).strokes[0].points:
            self.assertVector(point.vertex_color, (1, 0, 0, 1))
            self.assertAlmostEqual(point.opacity, 0.6)

    def test_scene_lighting_leaves_stroke_colors_alone(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene.render, "engine", scene.render.engine)
        self.addCleanup(setattr, scene, "world", scene.world)
        self.assertFalse(self.load([stroke(0, line())]).use_grease_pencil_lights)
        write_tilt(self.path, [stroke(0, line())])
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='GREASE_PENCIL', render_engine=addon.EEVEE,
                                  use_stroke_lights=True)
        self.assertFalse(bpy.context.object.use_grease_pencil_lights)

    def test_skips_unusable_strokes(self):
        write_tilt(self.path, [stroke(0, line(count=1)), stroke(0, [((math.nan, 0, 0), IDENTITY, 1)] * 2),
                               stroke(0, line())])
        result = addon.import_tilt(bpy.context, self.path)
        self.assertEqual((result.stroke_count, result.skipped_count), (1, 2))

    def test_shown_from_first_frame(self):
        bpy.context.scene.frame_set(50)
        self.addCleanup(bpy.context.scene.frame_set, 1)
        self.assertEqual(self.load([stroke(0, line())]).data.layers[0].frames[0].frame_number, 1)

    def test_bad_file_leaves_nothing_behind(self):
        write_tilt(self.path, [stroke(0, line())[:-10]])
        before = len(bpy.data.objects), len(bpy.data.materials)
        for contents in (None, b"not a sketch"):
            if contents:
                Path(self.path).write_bytes(contents)
            with self.assertRaises(RuntimeError):
                bpy.ops.import_scene.tilt(filepath=self.path)
        self.assertEqual((len(bpy.data.objects), len(bpy.data.materials)), before)

    def test_mesh_needs_render_engine(self):
        write_tilt(self.path, [stroke(0, line())])
        with self.assertRaisesRegex(RuntimeError, "Open Brush Render Engine"):
            bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH')


@unittest.skipUnless(ENGINE.exists(), f"Needs the Open Brush Render Engine add-on in {ENGINE}")
class MeshImportTest(ImportTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.engine = load_addon("open_brush_blender", ENGINE)
        cls.engine.register()

    @classmethod
    def tearDownClass(cls):
        cls.engine.unregister()
        super().tearDownClass()

    def load_meshes(self, *args, **kwargs):
        root = self.load(*args, import_as='MESH', **kwargs)
        self.assertEqual(root.type, 'EMPTY')
        return root, {ob.name.partition('.')[0]: ob for ob in root.children}

    def test_gp_sky_uses_the_world_gradient_without_adding_lamps(self):
        scene = bpy.context.scene
        original = scene.world
        self.addCleanup(setattr, scene, "world", original)
        write_tilt(self.path, [stroke(0, line())], Environment={
            "GradientColors": [[12, 17, 20, 255], [133, 186, 254, 255]],
            "GradientSkew": IDENTITY,
        })
        addon.import_tilt(bpy.context, self.path, open_brush=True, use_sky=False, use_lights=False)
        self.assertEqual(scene.world, original)
        result = addon.import_tilt(bpy.context, self.path, open_brush=True)
        self.assertFalse(result.object.children)
        nodes = scene.world.node_tree.nodes
        axis = next(n for n in nodes if n.get("open_brush_sky_axis"))
        self.assertVector(axis.inputs[1].default_value, (0, 0, 1))
        self.assertTrue(any(n.get("open_brush_sky_ramp") for n in nodes))

    def test_gp_suns_keep_roles_after_rename_and_ignore_placed_lights(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, "world", scene.world)
        lights = {"Ambient": [128, 128, 128],
                  "Shadow": {"Color": [1, 0, 0], "Orientation": IDENTITY},
                  "NoShadow": {"Color": [0, 1, 0], "Orientation": IDENTITY}}
        write_tilt(self.path, [stroke(0, line())], lights=lights)
        gp = addon.import_tilt(bpy.context, self.path, open_brush=True).object
        main = scene["open_brush_sun_Shadow"]
        main.name = "Key"
        self.assertEqual(scene["open_brush_sun_Shadow"], main)
        self.assertTrue(main.data.use_shadow)
        self.assertFalse(scene["open_brush_sun_NoShadow"].data.use_shadow)
        self.assertEqual(len(gp.children), 2)
        graph = bpy.context.evaluated_depsgraph_get()
        sg = self.engine.scene_graph
        ambient, key, fill = sg.brush_lighting(graph)
        self.assertVector(ambient, [128 / 255] * 3)
        self.assertVector(key[1], [1, 0, 0])
        self.assertVector(fill[1], [0, 1, 0])
        self.assertTrue(key[2])
        self.assertFalse(fill[2])
        sg.ambient_socket(scene.world).default_value = [0, 0, 1, 1]
        bpy.context.view_layer.update()
        self.assertVector(sg.brush_lighting(graph)[0], [0, 0, 1])
        lights["Shadow"]["Color"] = [0, 0, 0]
        write_tilt(self.path, [stroke(0, line())], lights=lights)
        addon.import_tilt(bpy.context, self.path, open_brush=True)
        self.assertNotIn("open_brush_sun_Shadow", scene)

    def test_engine_selection(self):
        render = bpy.context.scene.render
        self.addCleanup(setattr, render, "engine", render.engine)
        write_tilt(self.path, [stroke(5, line((0, R, 0, R), count=10))])
        with mock.patch.object(addon, "_has_wgpu", return_value=True):
            for mode in ("GREASE_PENCIL", "MESH", "CURVE"):
                for engine in ("OPENBRUSH", addon.EEVEE, "CYCLES", "CURRENT"):
                    previous = render.engine
                    if engine == "CYCLES" and not hasattr(bpy.context.scene, "cycles"):
                        continue
                    result = bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode,
                                                       render_engine=engine, use_lights=False)
                    self.assertEqual(result, {'FINISHED'})
                    self.assertEqual(render.engine, previous if engine == 'CURRENT' else engine)
                    ob = bpy.context.object
                    if mode == "MESH":
                        obj = ob.children[0]
                        self.assertEqual(obj.data["open_brush_guid"], ELECTRICITY)
                        self.assertEqual(obj.modifiers[0].show_render, render.engine != "OPENBRUSH")
                        self.assertEqual(obj.modifiers[0].show_viewport, render.engine != "OPENBRUSH")
                    elif mode == 'CURVE':
                        self.assertEqual(ob.children[0].type, 'CURVE')
                    else:
                        self.assertEqual(ob.type, 'GREASEPENCIL')

    def test_stream_appends_replay_data_without_replacing_edits(self):
        write_tilt(self.path, [stroke(0, line(count=10), size=0.5, scale=2)])
        layer = addon.pipeline.Layer("Live")
        layer.strokes = addon.importer.read_tilt(self.path)[0][0].strokes
        stream = addon.pipeline.stream_strokes
        root, _, _ = stream(bpy.context, layer.strokes, 'GREASE_PENCIL', 'CURRENT')
        root.name = "Edited stream"
        drawing = root.data.layers[0].frames[0].drawing
        drawing.attributes["radius"].data[0].value = 0.77
        layer.strokes[0].seed = 812
        same, _, _ = stream(bpy.context, layer.strokes, 'GREASE_PENCIL', 'CURRENT')
        self.assertEqual(root, same)
        self.assertAlmostEqual(drawing.attributes["radius"].data[0].value, 0.77)
        self.assertAlmostEqual(drawing.attributes["radius"].data[10].value, 0.025)
        self.assertEqual([x.value for x in drawing.attributes["open_brush_seed"].data], [0, 812])
        self.assertEqual(drawing.attributes["open_brush_time_ms"].data[19].value, 90)
        self.assertEqual(drawing.attributes["open_brush_scale"].data[1].value, 2)

    def test_stream_reuses_particle_material_and_keeps_previous_geometry(self):
        dots = "6a1cf9f9-032c-45ec-9b1d-a6680bee30f7"
        write_tilt(self.path, [stroke(0, line(count=20))], BrushIndex=[dots])
        strokes = addon.importer.read_tilt(self.path)[0][0].strokes
        stream = addon.pipeline.stream_strokes
        render = bpy.context.scene.render
        self.addCleanup(setattr, render, 'engine', render.engine)
        root, _, _ = stream(bpy.context, strokes, 'MESH', addon.EEVEE, 1)
        first, = root.children
        original = first.data
        first.location.x = 3
        self.assertEqual(first.active_material.displacement_method, 'BOTH')
        same, _, _ = stream(bpy.context, strokes, 'MESH', addon.EEVEE, 1)
        self.assertEqual(same, root)
        self.assertEqual(len(root.children), 2)
        self.assertEqual(first.data, original)
        self.assertEqual(first.location.x, 3)
        self.assertEqual(len({o.active_material for o in root.children}), 1)

    def test_curves_keep_width_and_distinct_colours(self):
        root = self.load([stroke(0, line(), scale=2), stroke(0, line(), color=(0, 1, 0, 1))],
                         import_as='CURVE')
        self.assertEqual(len(root.children), 2)
        self.assertEqual({tuple(c.active_material.diffuse_color) for c in root.children},
                         {(1, 0, 0, 1), (0, 1, 0, 1)})
        widths = sorted(c.data.splines[0].points[0].radius * c.data.bevel_depth for c in root.children)
        self.assertVector(widths, [0.025, 0.05])

    @staticmethod
    def geometry(meshes):
        result = {}
        for name, ob in meshes.items():
            for attribute in ob.data.attributes:
                field, size = {'FLOAT_VECTOR': ("vector", 3), 'FLOAT2': ("vector", 2), 'FLOAT_COLOR': ("color", 4),
                               'INT': ("value", 1)}.get(attribute.data_type, (None, 0))
                if field:
                    values = np.empty(len(attribute.data) * size, np.float32)
                    attribute.data.foreach_get(field, values)
                    result[name, attribute.name] = values.tobytes()
        return result

    def write_strokes_for_workers(self):
        """Enough strokes with different brushes, including one that makes nothing and a Quill one."""
        nowhere = [((0, 0, 0), IDENTITY, 1)] * 2
        strokes = [stroke(i % 6, line((0, R, 0, R), count=12 + i % 5), size=0.1 + i / 50) for i in range(48)]
        write_tilt(self.path, strokes + [stroke(0, nowhere)])
        parallel = addon.brush_meshes.parallel_strokes
        for name, value in (("MIN_POINTS", 0), ("POINTS_PER_WORKER", 200), ("POINTS_PER_BATCH", 60)):
            patch = mock.patch.object(parallel, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.pools = []
        start = parallel.start

        def record(*args):
            self.pools.append(start(*args))
            return self.pools[-1]

        patch = mock.patch.object(parallel, "start", record)
        patch.start()
        self.addCleanup(patch.stop)
        return parallel

    def import_geometry(self):
        result = addon.import_tilt(bpy.context, self.path, as_mesh=True)
        meshes = {ob.name.partition('.')[0]: ob for ob in result.object.children}
        return self.geometry(meshes), result.stroke_count, result.skipped_count, result.substitute_count

    def test_workers_make_the_same_meshes(self):
        parallel = self.write_strokes_for_workers()
        with mock.patch.object(parallel, "MIN_POINTS", 10 ** 9):
            expected = self.import_geometry()
        self.assertEqual(self.pools, [None])
        self.assertTrue(expected[0])
        with mock.patch.object(addon.brush_meshes.BrushLibrary, "build", side_effect=AssertionError("Not in a worker")):
            self.assertEqual(self.import_geometry(), expected)
        self.assertGreater(len(self.pools[1]._processes), 1)
        self.assertTrue(all(p.returncode is not None for p in self.pools[1]._processes))

        # Without any workers, or when they stop part way, the strokes are still built
        for name, python in (("missing", str(ROOT / "no-such-python")), ("broken", parallel.find_python())):
            with self.subTest(name), mock.patch.object(parallel, "find_python", return_value=python), \
                    mock.patch.object(parallel, "WORKER", ROOT / "no-such-worker.py"):
                self.assertEqual(self.import_geometry(), expected)
        with mock.patch.object(parallel, "find_python", return_value=None):
            self.assertEqual(self.import_geometry(), expected)
        self.assertIsNone(self.pools[-1])

    def test_worker_that_stops_part_way(self):
        parallel = self.write_strokes_for_workers()
        with mock.patch.object(parallel, "MIN_POINTS", 10 ** 9):
            expected = self.import_geometry()
        take = parallel.ParallelStrokes.take

        def stop_then_take(pool, index):
            if index == 5:
                for process in pool._processes:
                    process.kill()
            return take(pool, index)

        with mock.patch.object(parallel.ParallelStrokes, "take", stop_then_take):
            self.assertEqual(self.import_geometry(), expected)

    def test_cancelling_stops_workers(self):
        self.write_strokes_for_workers()
        objects = len(bpy.data.objects)
        steps = addon.importer.import_tilt_steps(bpy.context, self.path, as_mesh=True)
        next(steps)
        steps.close()
        pool, = self.pools
        self.assertTrue(pool._processes)
        self.assertTrue(all(p.returncode is not None for p in pool._processes))
        self.assertFalse(any(thread.is_alive() for thread in pool._threads))
        self.assertEqual(len(bpy.data.objects), objects)

    def test_missing_wgpu_does_not_partially_import(self):
        write_tilt(self.path, [stroke(0, line())])
        before = len(bpy.data.objects), bpy.context.scene.render.engine
        with mock.patch.object(addon, "_has_wgpu", return_value=False):
            for mode in ("GREASE_PENCIL", "MESH", "CURVE"):
                with self.assertRaisesRegex(RuntimeError, "GPU support"):
                    bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode, render_engine="OPENBRUSH")
                self.assertEqual((len(bpy.data.objects), bpy.context.scene.render.engine), before)

    def test_cycles_transparent_bounces(self):
        scene = bpy.context.scene
        if not hasattr(scene, "cycles"):
            self.skipTest("Cycles is disabled")
        self.addCleanup(setattr, scene.render, "engine", scene.render.engine)
        self.addCleanup(setattr, scene.cycles, "transparent_max_bounces", scene.cycles.transparent_max_bounces)
        write_tilt(self.path, [stroke(5, line((0, R, 0, R), count=10))])
        for mode, engine, options, expected in (
                ("MESH", "CYCLES", {}, 128), ("MESH", "CYCLES", {"transparent_bounces": 40}, 40),
                ("MESH", "CURRENT", {}, 8), ("MESH", addon.EEVEE, {}, 8), ("GREASE_PENCIL", "CYCLES", {}, 8)):
            with self.subTest(mode=mode, engine=engine, options=options):
                scene.render.engine = "CYCLES"
                scene.cycles.transparent_max_bounces = 8
                bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode, render_engine=engine,
                                          use_lights=False, **options)
                self.assertEqual(scene.cycles.transparent_max_bounces, expected)

    def test_transparent_bounces_shown_for_cycles_meshes(self):
        settings = bpy.context.window_manager.open_brush_tilt
        for name in ("import_as", "render_engine"):
            self.addCleanup(setattr, settings, name, getattr(settings, name))
        for mode, engine, shown in (("MESH", "CYCLES", True), ("MESH", addon.EEVEE, False),
                                    ("MESH", "CURRENT", False), ("CURVE", "CYCLES", False)):
            settings.import_as, settings.render_engine = mode, engine
            layout = mock.Mock()
            settings.draw_options(layout, bpy.context)
            self.assertEqual("transparent_bounces" in [c.args[1] for c in layout.prop.call_args_list], shown)

    def test_settings_are_remembered(self):
        saved = sys.modules[addon.__name__ + ".saved_settings"]
        wm = bpy.context.window_manager
        file = Path(self.dir.name) / "import_settings.json"
        self.addCleanup(saved._restore_all)  # Runs after the patch ends, so goes back to the defaults
        with mock.patch.object(saved, "_file", return_value=file):
            settings = wm.open_brush_tilt
            settings.render_engine, settings.transparent_bounces, settings.use_sky = 'CYCLES', 64, True
            wm.open_brush_gltf.use_glow = True
            data = json.loads(file.read_text())
            self.assertEqual(data["open_brush_tilt"],
                             {"render_engine": 'CYCLES', "transparent_bounces": 64, "use_sky": True})
            self.assertEqual(data["open_brush_gltf"], {"use_glow": True})
            settings.use_sky = False  # Back to the default
            self.assertNotIn("use_sky", json.loads(file.read_text())["open_brush_tilt"])
            before = file.read_text()
            addon.unregister()
            addon.register()
            settings = wm.open_brush_tilt
            self.assertEqual((settings.render_engine, settings.transparent_bounces, settings.use_sky, settings.import_as),
                             ('CYCLES', 64, False, 'MESH'))
            self.assertTrue(wm.open_brush_gltf.use_glow)
            # Scripts don't change them
            write_tilt(self.path, [stroke(5, line((0, R, 0, R), count=10))])
            bpy.ops.import_scene.tilt(filepath=self.path, import_as='CURVE')
            self.assertEqual(file.read_text(), before)
            for text in ('{"open_brush_tilt": {"render_engine": "GONE", "gone": 1, "use_text": false}}', "[]", "{"):
                file.write_text(text)
                saved._restore_all()
                self.assertEqual(settings.render_engine, addon.EEVEE)
                self.assertEqual(settings.use_text, "false" not in text)

    def test_lights_and_sky_for_strokes(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene.render, "engine", scene.render.engine)
        light = {"PunctualLightType": 2, "LightColor": [1, 1, 1], "Intensity": 1,
                 "Transform": [[0, 0, 0], [0, 0, 0, 1], 1], "LayerId": 1}
        write_tilt(self.path, [stroke(5, line((0, R, 0, R), count=10))],
                   layers=[{"Name": "Main", "Visible": True}, {"Name": "Hidden", "Visible": False}],
                   EnvironmentPreset="ab080599-e465-4a6d-8587-43bf495af68b", LightIndex=[light])
        for mode in ("GREASE_PENCIL", "CURVE"):
            for engine in (addon.EEVEE, "CURRENT"):
                for lights, sky in ((False, False), (True, False), (False, True)):
                    with self.subTest(mode=mode, engine=engine, lights=lights, sky=sky):
                        scene.render.engine = addon.EEVEE
                        world, before = scene.world, set(bpy.data.objects)
                        bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode, render_engine=engine,
                                                  use_stroke_lights=lights, use_stroke_sky=sky)
                        new = [ob for ob in set(bpy.data.objects) - before if ob.type == 'LIGHT']
                        points = [ob for ob in new if ob.data.type == 'POINT']
                        self.assertEqual(bool(new), lights)
                        self.assertEqual([ob.hide_render for ob in points], [True] if lights else [])
                        self.assertEqual(scene.world != world, lights or sky)
                        if lights or sky:
                            ramps = [n for n in scene.world.node_tree.nodes if n.type == 'VALTORGB']
                            self.assertEqual(bool(ramps), sky)

    def test_eevee_additive_boost_is_local_and_adjustable(self):
        from open_brush_importer.open_brush_materials.build import get_material
        highlighter = "cf019139-d41c-4eb0-a1d0-5cf54b0a42f3"
        points = line((0, R, 0, R), count=20)
        dots = "6a1cf9f9-032c-45ec-9b1d-a6680bee30f7"
        write_tilt(self.path, [stroke(i, points) for i in range(3)], BrushIndex=[highlighter, INK, dots])
        scene = bpy.context.scene
        self.addCleanup(setattr, scene.render, "engine", scene.render.engine)
        original = get_material(highlighter)
        transform = scene.view_settings.view_transform
        for boost in (0., 2.5):
            bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', render_engine=addon.EEVEE,
                                      additive_boost=boost, use_lights=False)
            root = bpy.context.object
            mats = {o.data["open_brush_guid"]: o.active_material for o in root.children if o.type == 'MESH'}
            self.assertEqual(scene.view_settings.view_transform, transform)
            self.assertEqual(mats[INK], get_material(INK))
            self.assertEqual(get_material(highlighter), original)
            self.assertEqual(root["Additive Boost"], boost)
            self.assertNotEqual(mats[highlighter], original)
            tree = mats[highlighter].node_tree
            # Dots also has m_RenderBackfaces set, but has no duplicate ribbon faces.
            def paired_nodes(material):
                return [n for n in material.node_tree.nodes
                        if n.type == 'GROUP' and n.node_tree.get('open_brush_ribbon_faces')]
            self.assertEqual(len(paired_nodes(mats[highlighter])), 1)
            self.assertFalse(paired_nodes(mats[dots]))
            self.assertFalse(paired_nodes(original))
            mix = next(n for n in tree.nodes if n.label == "Additive Boost")
            strength = next(n for n in tree.nodes if n.type == 'EMISSION').inputs['Strength']
            for value in (2.5, 4., 1., .4, 0.):
                root["Additive Boost"] = value
                root.update_tag()
                bpy.context.view_layer.update()
                self.assertAlmostEqual(mix.inputs[0].default_value, min(1., value))
                self.assertAlmostEqual(strength.default_value, max(1., value))

    def test_mesh_upgrades_only_identical_brushes(self):
        old_ink = "c0012095-3ffd-4040-8ee1-fc180d346eaa"
        old_flat = "55303bc4-c749-4a72-98d9-d23e68e76e18"
        points = line((0, R, 0, R), count=20)
        write_tilt(self.path, [stroke(0, points), stroke(1, points), stroke(2, points)],
                   BrushIndex=[old_ink, INK, old_flat])
        root = addon.import_tilt(bpy.context, self.path, as_mesh=True, open_brush=True).object
        meshes = {obj.data["open_brush_guid"]: obj for obj in root.children if obj.type == "MESH"}
        self.assertEqual(set(meshes), {INK, old_flat})
        self.assertFalse(meshes[INK].active_material.use_backface_culling)
        self.assertEqual(self.engine.strokes.resolve_descriptor(INK).shader_name, "Brush/StandardDoubleSided")

    def test_material_made_before_enabling_the_render_engine(self):
        highlighter = "cf019139-d41c-4eb0-a1d0-5cf54b0a42f3"
        self.engine.unregister()
        try:
            self.load([stroke(0, line())], BrushIndex=[highlighter])
        finally:
            self.engine.register()
        ob = self.load([stroke(0, line())], BrushIndex=[highlighter])
        name = ob.data.materials[0].openbrush.brush
        self.assertNotEqual(name, 'SCENE')
        # Renderers read the evaluated copy, which Blender only refreshes when told to
        evaluated = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        self.assertEqual(evaluated.data.materials[0].openbrush.brush, name)

    def test_note_when_brushes_are_drawn_flat(self):
        for geometry in ("GREASE_PENCIL", "CURVE", "MESH"):
            for engine in (addon.EEVEE, "CYCLES", "OPENBRUSH"):
                with self.subTest(geometry=geometry, engine=engine), \
                        mock.patch.object(addon, "engine_error", return_value=None):
                    layout = mock.MagicMock()
                    options = mock.MagicMock(import_as=geometry, render_engine=engine)
                    options._engine.return_value = engine
                    addon.TiltOptions.draw_options(options, layout, bpy.context)
                    text = str(layout.mock_calls)
                    self.assertEqual("Use Mesh for real brushes" in text,
                                     geometry != "MESH" and engine != "OPENBRUSH")

    def test_mesh_and_gp_replay_dots(self):
        dots = "6a1cf9f9-032c-45ec-9b1d-a6680bee30f7"
        points = [((i * 0.5, 0, 0), IDENTITY, 0.3 + i * 0.01) for i in range(40)]
        write_tilt(self.path, [stroke(0, points, size=0.5, scale=2)], BrushIndex=[dots])
        ctx = bpy.context
        gp = addon.import_tilt(ctx, self.path).object
        root = addon.import_tilt(ctx, self.path, as_mesh=True, open_brush=True, use_lights=False).object
        graph = ctx.evaluated_depsgraph_get()
        sg = self.engine.scene_graph
        st = self.engine.engine.frame_settings(ctx.scene)
        def capture():
            obj = gp.evaluated_get(graph)
            return sg._capture_gp_object(obj, np.eye(4), graph, ctx.view_layer.name).layers[0][0]
        record = capture()
        self.assertEqual(record.recorded.timestamps[-1], 390)
        mesh = sg._capture_mesh(root.children[0].evaluated_get(graph), np.eye(4), {})
        items = self.engine.strokes
        a = items._gp_stroke_items(record, gp.name, None, st, 0)[0]
        b = items._mesh_surface_items(mesh, st)[0]
        self.assertEqual(a.descriptor.brush_guid, dots)
        self.assertEqual(b.descriptor.brush_guid, dots)
        for attr in ("vertices", "normals", "uv0", "uv1", "triangles"):
            np.testing.assert_allclose(getattr(a.mesh, attr), getattr(b.mesh, attr), atol=1e-5, err_msg=attr)
        drawing = gp.data.layers[0].frames[0].drawing
        drawing.attributes["radius"].data[0].value *= 2
        gp.data.update_tag()
        ctx.view_layer.update()
        self.assertFalse(hasattr(capture(), "recorded"))

    def test_matte_hull_shows_inside_faces_without_changing_gltf(self):
        from open_brush_importer.open_brush_materials.build import get_material
        guid = "79348357-432d-4746-8e29-0e25c112e3aa"
        shared = get_material(guid)
        original = shared.use_backface_culling
        points = [((x, y, z), IDENTITY, 1) for x, y, z in
                  [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0), (0, 0, 2), (2, 0, 2), (2, 2, 2)]]
        _, meshes = self.load_meshes([stroke(0, points)], BrushIndex=[guid])
        self.assertFalse(meshes["MatteHull"].active_material.use_backface_culling)
        self.assertEqual(get_material(guid), shared)
        self.assertEqual(shared.use_backface_culling, original)

    def test_membranes(self):
        """They fill the stroke, and blend the points' colors across it."""
        guids = {"MatteMembrane": "528fc9e8-5b95-48f3-b3f0-67ac5236f010",
                 "ShinyMembrane": "63b09da0-a6a6-4f86-a48a-28cc53fd64de",
                 "DiamondMembrane": "4f070b71-da25-48c4-9322-e9216d921562",
                 "OutlinedMembrane": "6d76574c-9f97-4705-b127-f5cc19c80fe3"}
        angles = np.linspace(0, 2 * np.pi, 64, endpoint=False)
        loop = [((5 * math.cos(a), 5 * math.sin(a), 0), IDENTITY, 1) for a in angles]
        colors = [(255, 0, 0, 255) if a < np.pi else (0, 0, 255, 255) for a in angles]
        _, meshes = self.load_meshes([stroke(i, loop, colors=(1, colors)) for i in range(len(guids))],
                                     BrushIndex=list(guids.values()))
        self.assertEqual(set(meshes), set(guids))
        for name, ob in meshes.items():
            with self.subTest(name):
                self.assertTrue(ob.active_material.name.startswith(f"OpenBrush_{name}"))
                self.assertFalse(ob.active_material.use_backface_culling)
                positions = np.array([v.co for v in ob.data.vertices])
                self.assertLess(np.linalg.norm(positions, axis=1).min(), 0.01)
                self.assertEqual(len(ob.data.polygons), 1628 + (384 * 8 if name == "OutlinedMembrane" else 0))
                middle = ob.data.color_attributes["Col"].data[int(np.linalg.norm(positions, axis=1).argmin())].color
                self.assertGreater(min(middle[0], middle[2]), 0.1)

    def test_dark_fades_at_the_ends(self):
        points = [((i * 0.5, 0, 0), IDENTITY, 1) for i in range(12)]
        _, meshes = self.load_meshes([stroke(0, points)], BrushIndex=["61820308-bae0-48d4-8288-a7d4e6734d2f"])
        mesh = meshes["Dark"].data
        x = np.array([v.co.x for v in mesh.vertices])
        alpha = np.array([c.color[3] for c in mesh.color_attributes["Col"].data])
        self.assertEqual((alpha[x == x.min()].max(), alpha[x == x.max()].max()), (0, 0))
        self.assertEqual(alpha[(x > 0.15) & (x < 0.35)].min(), 1)

    def test_quill_ribbon(self):
        _, meshes = self.load_meshes([stroke(2, line((0, R, 0, R)), size=2, color=(0, 1, 0, 0.5))])
        mesh = meshes["QuillRibbon"].data
        # 2 units wide at half pressure, running along X with its edges in Y
        self.assertEqual((len(mesh.vertices), mesh.materials[0].name), (6, "OpenBrush_QuillRibbon"))
        self.assertVector(mesh.vertices[0].co, (0, 0.35, 0.2))
        self.assertVector(mesh.vertices[5].co, (0.2, 0.25, 0.2))
        self.assertVector(mesh.color_attributes["Col"].data[0].color, (0, 1, 0, 0.5))

    def test_quill_faces_match_normals(self):
        # Pointing along the stroke, so the ribbon lies flat
        _, meshes = self.load_meshes([stroke(2, line((0, R, 0, R)))])
        mesh = meshes["QuillRibbon"].data
        self.assertEqual(len(mesh.polygons), 4)
        for face in mesh.polygons:
            self.assertVector(face.normal, (0, 0, 1))
            self.assertVector(mesh.corner_normals[face.loop_start].vector, (0, 0, 1))

    def test_layers(self):
        root, _ = self.load_meshes(
            [stroke(2, line(), layer=0), stroke(2, line(), layer=1)],
            layers=[{"Name": "Base", "Visible": True}, {
                "Name": "Moved", "Visible": False, "Transform": [[0, 10, 0], [0, R, 0, R], 2]}])
        collections = root.users_collection[0].children
        self.assertEqual([c.hide_render for c in collections], [False, True])
        moved = np.array([v.co for v in collections[1].objects[0].data.vertices])
        self.assertVector(moved.mean(0), (0.6, -0.2, 1.4))

    def test_double_sided_brush_has_one_set_of_faces(self):
        points = [((i * 0.5, 0, 0), (0, R, 0, R), 1) for i in range(10)]
        _, meshes = self.load_meshes([stroke(3, points)])
        mesh = meshes["OilPaint"].data
        self.assertGreater(len(mesh.polygons), 0)
        faces = [tuple(sorted(tuple(round(x, 5) for x in mesh.vertices[v].co) for v in f.vertices)) for f in mesh.polygons]
        self.assertEqual(len(faces), len(set(faces)))
        self.assertEqual(len(mesh.uv_layers), 1)

    def test_point_colors(self):
        points = [((i * 0.5, 0, 0), (0, R, 0, R), 1) for i in range(8)]
        colors = (1, [(255, 0, 0, 255)] * 4 + [(0, 0, 255, 255)] * 4)
        _, meshes = self.load_meshes([stroke(3, points, colors=colors)])
        mesh = meshes["OilPaint"].data
        for vertex, color in zip(mesh.vertices, mesh.color_attributes["Col"].data):
            # The color changes between points 3 and 4
            if abs(vertex.co.x - 0.175) > 0.02:
                self.assertVector(color.color[:3], (1, 0, 0) if vertex.co.x < 0.175 else (0, 0, 1))

    def test_stroke_that_cannot_be_drawn_is_skipped(self):
        points = [((i * 0.5, 0, 0), (0, R, 0, R), 1) for i in range(10)]
        write_tilt(self.path, [stroke(3, points), stroke(3, points)])
        pointer = sys.modules["open_brush_blender.openbrush.canvas"].Pointer
        with mock.patch.object(pointer, "RecreateLineFromMemory", autospec=True,
                               side_effect=[ZeroDivisionError(), mock.DEFAULT]) as patched:
            patched.return_value = None
            result = addon.import_tilt(bpy.context, self.path, as_mesh=True)
        self.assertEqual((result.stroke_count, result.skipped_count), (0, 2))

    def test_materials(self):
        points = [((i * 0.5, 0, 0), (0, R, 0, R), 1) for i in range(10)]
        _, meshes = self.load_meshes([stroke(3, points), stroke(5, points), stroke(4, points)])
        images = [n.image.name for n in meshes["OilPaint"].data.materials[0].node_tree.nodes if n.type == 'TEX_IMAGE']
        self.assertTrue(images and all("OilPaint" in name for name in images))
        self.assertFalse(meshes["OilPaint"].modifiers)
        # Electricity moves, so it needs Geometry Nodes too
        self.assertEqual(meshes["Electricity"].modifiers[0].node_group.name, "OpenBrush_Electricity")
        self.assertEqual(meshes["Unknown"].data.materials[0].name, "OpenBrush_Flat")

    def test_preset_lighting_and_fog(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, "world", scene.world)
        standard = "ab080599-e465-4a6d-8587-43bf495af68b"
        write_tilt(self.path, [stroke(2, line())], EnvironmentPreset=standard.upper())
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_fog=True)
        root = bpy.context.object
        self.assertEqual(len([o for o in root.children if o.type == 'LIGHT']), 2)
        self.assertVector(scene.world.color, [0.127438] * 3)
        self.assertTrue(any(n.type == 'VALTORGB' for n in scene.world.node_tree.nodes))
        tree = getattr(scene, 'compositing_node_group', None) or scene.node_tree
        self.assertTrue(any(n.get('open_brush_fog') for n in tree.nodes))

    def test_preset_overrides_and_spot(self):
        from mathutils import Vector
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, "world", scene.world)
        root, _ = self.load_meshes(
            [stroke(2, line())], EnvironmentPreset="ab080599-e465-4a6d-8587-43bf495af68b",
            lights={"Ambient": [255, 0, 0, 255]},
            layers=[{"Name": "Spot", "Transform": [[1, 0, 0], IDENTITY, 2]}],
            Environment={"GradientColors": [[255, 0, 0, 255], [0, 255, 0, 255]],
                         "GradientSkew": [0, 0, R, R]},
            LightIndex=[{"Transform": [[1, 2, 3], IDENTITY, 1], "PunctualLightType": 0,
                         "LightColor": [1, 1, 1, 1], "Intensity": 1, "Range": 20,
                         "OuterConeAngle": 60, "InnerConeAngle": 30}])
        spot, = [o for o in root.children if o.type == 'LIGHT']
        self.assertEqual(spot.data.type, 'SPOT')
        self.assertVector(spot.location, (0.3, 0.6, 0.4))
        self.assertVector(spot.rotation_quaternion @ Vector((0, 0, -1)), (0, 1, 0))
        self.assertAlmostEqual(spot.data.spot_size, math.pi / 3, places=5)
        self.assertAlmostEqual(spot.data.cutoff_distance, 2)
        self.assertVector(scene.world.color, (1, 0, 0))
        dot = next(n for n in scene.world.node_tree.nodes if n.type == 'VECT_MATH')
        self.assertVector(dot.inputs[1].default_value, (-1, 0, 0))

    def test_thumbnail_camera(self):
        from mathutils import Vector
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, 'camera', scene.camera)
        old = scene.camera
        write_tilt(self.path, [stroke(2, line())],
                   SceneTransformInRoomSpace=[[5, 0, 0], [0, R, 0, R], 2],
                   ThumbnailCameraTransformInRoomSpace=[[7, 4, 0], [0, R, 0, R], 1])
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_camera=False)
        self.assertEqual(scene.camera, old)
        for mode in ('MESH', 'GREASE_PENCIL'):
            bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode, use_camera=True)
            camera = scene.camera
            self.assertEqual(camera.parent, bpy.context.object)
            self.assertVector(camera.location, (0, 0.1, 0.2))
            self.assertVector(camera.rotation_quaternion @ Vector((0, 0, -1)), (0, 1, 0))
            self.assertVector(camera.rotation_quaternion @ Vector((0, 1, 0)), (0, 0, 1))
            self.assertAlmostEqual(camera.data.angle_y, math.radians(80), places=5)
        write_tilt(self.path, [], ThumbnailCameraTransformInRoomSpace=[[0, 0, 0], [0] * 4, 1])
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_camera=True)
        self.assertEqual(scene.camera, camera)

    def test_stroke_playback(self):
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, 'frame_end', scene.frame_end)
        self.addCleanup(scene.frame_set, scene.frame_current)
        scene.frame_end = scene.frame_start + 10
        write_tilt(self.path, [stroke(2, line((0, R, 0, R), count=11))])
        for mode in ('GREASE_PENCIL', 'MESH'):
            bpy.ops.import_scene.tilt(filepath=self.path, import_as=mode, playback='FIT')
            root = bpy.context.object
            ob = root if mode == 'GREASE_PENCIL' else root.children[0]
            counts = []
            for offset in (0, 5, 10):
                scene.frame_set(scene.frame_start + offset)
                data = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
                if mode == 'MESH':
                    counts.append(len(data.polygons))
                else:
                    drawing = data.layers[0].current_frame().drawing
                    counts.append(sum(len(s.points) for s in drawing.strokes))
            self.assertEqual(counts, [0, 10, 20] if mode == 'MESH' else [1, 6, 11])
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='GREASE_PENCIL', playback='REALTIME')
        drawing = bpy.context.object.data.layers[0].frames[0].drawing
        self.assertEqual(drawing.attributes['open_brush_frame'].data[-1].value,
                         scene.frame_start + round(scene.render.fps / scene.render.fps_base * 0.1))

    def test_custom_lights(self):
        from mathutils import Vector
        scene = bpy.context.scene
        old_world = scene.world
        self.addCleanup(setattr, scene, "world", old_world)
        lights = {
            "Ambient": [128, 0, 255, 255],
            "Shadow": {"Orientation": IDENTITY, "Color": [1, 0, 0, 1]},
            "NoShadow": {"Orientation": [R, 0, 0, R], "Color": [0, 0.5, 0, 1]},
        }
        root, _ = self.load_meshes([stroke(2, line())], lights=lights)
        suns = {ob.data.use_shadow: ob for ob in root.children if ob.type == 'LIGHT'}
        self.assertEqual(set(suns), {True, False})
        for shadow, direction in ((True, (0, 1, 0)), (False, (0, 0, -1))):
            sun = suns[shadow]
            self.assertEqual(sun.data.type, 'SUN')
            self.assertVector(sun.rotation_quaternion @ Vector((0, 0, -1)), direction)
        self.assertVector(suns[True].data.color, (1, 0, 0))
        self.assertAlmostEqual(suns[True].data.energy, math.pi, places=5)
        self.assertAlmostEqual(suns[False].data.energy, math.pi * 0.214041, places=5)
        self.assertNotEqual(scene.world, old_world)
        bg = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
        self.assertVector(bg.inputs['Color'].default_value, (0.215861, 0, 1, 1))

    def test_lighting_is_optional(self):
        lights = {"Ambient": [255] * 4, "Shadow": {"Orientation": IDENTITY, "Color": [1] * 4}}
        world = bpy.context.scene.world
        before = set(bpy.data.lights)
        write_tilt(self.path, [stroke(2, line())], lights=lights)
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_lights=False)
        bpy.ops.import_scene.tilt(filepath=self.path, import_as='GREASE_PENCIL')
        self.load_meshes([stroke(2, line())])
        self.load_meshes([stroke(2, line())], lights={
            "Ambient": [], "Shadow": {"Color": [0, 0, 0, 1], "Orientation": IDENTITY},
            "NoShadow": {"Color": [1] * 4, "Orientation": [0] * 4}})
        self.assertEqual(set(bpy.data.lights), before)
        self.assertEqual(bpy.context.scene.world, world)

    def test_sky_and_lights_are_separate(self):
        lights = {"Ambient": [255] * 4, "Shadow": {"Orientation": IDENTITY, "Color": [1] * 4}}
        environment = {"GradientColors": [[255, 0, 0, 255], [0, 0, 255, 255]]}
        write_tilt(self.path, [stroke(2, line())], lights=lights, Environment=environment)
        for use_lights, use_sky in ((True, False), (False, True)):
            before = set(bpy.data.lights)
            bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_lights=use_lights, use_sky=use_sky)
            self.assertEqual(set(bpy.data.lights) != before, use_lights)
            nodes = bpy.context.scene.world.node_tree.nodes
            self.assertEqual(any(n.type == 'VALTORGB' for n in nodes), use_sky)

    def test_other_addons_can_import_in_steps(self):
        write_tilt(self.path, [stroke(2, line())] * 4)
        settings = bpy.context.window_manager.open_brush_tilt
        objects, world = set(bpy.data.objects), bpy.context.scene.world
        steps = settings.import_steps(bpy.context, self.path)
        self.assertEqual(next(steps), 0.25)
        steps.close()
        self.assertEqual(set(bpy.data.objects), objects)

        steps, progress = settings.import_steps(bpy.context, self.path), []
        with self.assertRaises(StopIteration) as done:
            while True:
                progress.append(next(steps))
        self.assertEqual(progress, [0.25, 0.5, 0.75, 1])
        self.assertEqual(done.exception.value, ('INFO', "Imported 4 strokes"))
        self.assertEqual(bpy.context.scene.world, world)
    def test_glow_is_optional(self):
        def glares():
            tree = getattr(bpy.context.scene, 'compositing_node_group', None) or getattr(bpy.context.scene, 'node_tree', None)
            return [n for n in tree.nodes if n.bl_idname == 'CompositorNodeGlare'] if tree else []
        write_tilt(self.path, [stroke(2, line())])
        for glow, count in ((False, 0), (True, 1), (True, 1)):
            bpy.ops.import_scene.tilt(filepath=self.path, import_as='MESH', use_glow=glow)
            self.assertEqual(len(glares()), count)

    def test_unknown_brush_uses_a_substitute(self):
        points = [((i * 0.5, 0, 0), (0, R, 0, R), 1) for i in range(10)]
        write_tilt(self.path, [stroke(4, points), stroke(0, points)])
        result = addon.import_tilt(bpy.context, self.path, as_mesh=True)
        self.assertEqual((result.stroke_count, result.skipped_count, result.substitute_count), (2, 0, 1))


if __name__ == "__main__":
    loader = unittest.defaultTestLoader
    result = unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite(
        loader.loadTestsFromTestCase(case) for case in (GreasePencilImportTest, MeshImportTest)))
    if not result.wasSuccessful():
        raise SystemExit(1)

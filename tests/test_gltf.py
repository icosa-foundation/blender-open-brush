"""Run with: blender -b --factory-startup --python-exit-code 1 -P tests/test_gltf.py"""

import base64
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
NAME = "open_brush_importer"
sys.dont_write_bytecode = True

spec = importlib.util.spec_from_file_location(NAME, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
addon = importlib.util.module_from_spec(spec)
sys.modules[NAME] = addon
spec.loader.exec_module(addon)

TILT_BRUSH = "Tilt Brush 23.3"
NEW = "Open Brush UnityGLTF Exporter 2.0"
OIL_PAINT = "f72ec0e7-a844-4e38-82e3-140c44772699"
EMBERS = "02ffb866-7fb2-4d15-b761-1012cefb1360"
SQUARE = [(0, 0, 0), (2, 0, 0), (0, 2, 0), (2, 2, 0)]
UVS = [(0, 0), (1, 0), (0, 1), (1, 1)]
FACES = [0, 1, 2, 2, 1, 3]


def write_gltf(path, generator, material, attributes, faces=FACES):
    """attributes: {name: rows of floats, or of bytes if they're a uint8 array}"""
    data, views, accessors, numbers = b"", [], [], {}
    for name, rows in [*attributes.items(), ("faces", np.array(faces, np.uint16))]:
        rows = np.asarray(rows)
        if rows.dtype not in (np.uint8, np.uint16):
            rows = rows.astype(np.float32)
        numbers[name] = len(accessors)
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": rows.nbytes})
        accessor = {
            "bufferView": len(views) - 1, "count": len(rows),
            "componentType": {"uint8": 5121, "uint16": 5123, "float32": 5126}[rows.dtype.name],
            "type": "SCALAR" if rows.ndim == 1 else f"VEC{rows.shape[1]}",
        }
        if rows.dtype == np.uint8:
            accessor["normalized"] = True
        if name == "POSITION":
            accessor.update(min=rows.min(0).tolist(), max=rows.max(0).tolist())
        accessors.append(accessor)
        data += rows.tobytes() + b"\0" * (-rows.nbytes % 4)
    indices = numbers.pop("faces")
    Path(path).write_text(json.dumps({
        "asset": {"version": "2.0", "generator": generator}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}], "materials": [material],
        "meshes": [{"primitives": [{"attributes": numbers, "indices": indices, "material": 0}]}],
        "buffers": [{"byteLength": len(data), "uri": "data:application/octet-stream;base64," + base64.b64encode(data).decode()}],
        "bufferViews": views, "accessors": accessors,
        "images": [{"uri": "https://www.example.com/gone.png"}], "textures": [{"source": 0}],
    }))


def tilt_brush_material(guid):
    return {"name": "brush_Something", "extensions": {"GOOGLE_tilt_brush_material": {"guid": guid}},
            "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}


class GltfTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        addon.register()
        # Blender only asks add-ons that are turned on
        bpy.context.preferences.addons.new().module = NAME

    def setUp(self):
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob)
        settings = bpy.context.window_manager.open_brush_gltf
        settings.use_brushes, settings.use_glow = True, False

    def load(self, *args, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "sketch.gltf")
            write_gltf(path, *args, **kwargs)
            self.assertEqual(bpy.ops.import_scene.gltf(filepath=path), {'FINISHED'})
        ob, = (ob for ob in bpy.data.objects if ob.type == 'MESH')
        return ob

    def values(self, ob, name):
        attribute = ob.data.attributes[name]
        return [tuple(round(x, 4) for x in (v.color if attribute.data_type == 'FLOAT_COLOR' else v.vector))
                for v in attribute.data]

    def test_tilt_brush(self):
        images = len(bpy.data.images)
        ob = self.load(TILT_BRUSH, tilt_brush_material(OIL_PAINT), {
            "POSITION": SQUARE, "TEXCOORD_0": UVS, "_TB_UNITY_TEXCOORD_0": UVS, "_TB_TIMESTAMP": SQUARE,
            "COLOR_0": np.array([(128, 0, 255, 255)] * 4, np.uint8)})
        self.assertEqual([m.name for m in ob.data.materials], ["OpenBrush_OilPaint"])
        # These bytes are display colors
        self.assertEqual(self.values(ob, "Col")[0], (0.2159, 0, 1, 1))
        self.assertNotIn("Color", ob.data.color_attributes)
        self.assertNotIn("brush_Something", bpy.data.materials)
        # The missing texture isn't asked for, only our own two are loaded
        self.assertEqual(len(bpy.data.images), images + 2)

    def test_tilt_brush_particles(self):
        ob = self.load(TILT_BRUSH, tilt_brush_material(EMBERS), {
            "POSITION": SQUARE, "TEXCOORD_0": UVS, "COLOR_0": [(0.5, 0.5, 0.5, 1)] * 4,
            # Different sizes, which Blender before 5.1 can't read
            "_TB_UNITY_TEXCOORD_0": [(u, v, 0.7, 9) for u, v in UVS],
            "_TB_UNITY_TEXCOORD_1": [(1, 2, 3)] * 4, "_TB_UNITY_NORMAL": [(4, 5, 6)] * 4})
        self.assertEqual(self.values(ob, "texcoord0")[0], (0, 1, 0.7))
        self.assertEqual(self.values(ob, "texcoord1")[0], (1, -3, 2))
        self.assertEqual(self.values(ob, "normal_data")[0], (4, -6, 5))
        self.assertEqual(self.values(ob, "Col")[0], (0.5, 0.5, 0.5, 1))
        self.assertEqual(ob.modifiers[0].node_group.name, "OpenBrush_Embers")

    def test_new_export(self):
        attributes = {"POSITION": SQUARE, "NORMAL": [(1, 1, 5)] * 4, "TEXCOORD_0": UVS, "TEXCOORD_1": [(0.3, 0)] * 4,
                      "COLOR_0": [(0.5, 0.5, 0.5, 1)] * 4}
        ob = self.load(NEW, {"name": "ob-Rising Bubbles"}, attributes)
        self.assertEqual(self.values(ob, "normal_data")[0], (1, -5, 1))
        self.assertEqual(ob.modifiers[0].node_group.name, "OpenBrush_Rising Bubbles (baked)")
        self.setUp()
        ob = self.load(NEW, {"name": "ob-Sparks"}, attributes)
        self.assertEqual((ob.data.materials[0].name, len(ob.modifiers)), ("OpenBrush_Sparks", 0))

    def test_backs_are_removed(self):
        ob = self.load(NEW, {"name": "ob-DoubleFlat"}, {
            "POSITION": SQUARE * 2, "TEXCOORD_0": UVS * 2, "COLOR_0": [(1, 0, 0, 1)] * 4 + [(0, 1, 0, 1)] * 4},
            faces=FACES + [4, 6, 5, 6, 7, 5])
        self.assertEqual((len(ob.data.polygons), len(ob.data.vertices)), (2, 8))
        self.assertEqual({v for face in ob.data.polygons for v in face.vertices}, {0, 1, 2, 3})

    def test_other_files_are_left_alone(self):
        # Also the name of a brush
        ob = self.load("Something else", {"name": "Paper"}, {"POSITION": SQUARE, "TEXCOORD_0": UVS})
        self.assertEqual(ob.data.materials[0].name.partition('.')[0], "Paper")
        self.assertNotIn("Col", ob.data.attributes)

    def test_can_be_turned_off(self):
        bpy.context.window_manager.open_brush_gltf.use_brushes = False
        ob = self.load(NEW, {"name": "ob-Sparks"}, {"POSITION": SQUARE, "TEXCOORD_0": UVS})
        self.assertEqual(ob.data.materials[0].name.partition('.')[0], "ob-Sparks")

    def test_glow(self):
        bpy.context.window_manager.open_brush_gltf.use_glow = True
        self.load(NEW, {"name": "ob-Light"}, {"POSITION": SQUARE, "TEXCOORD_0": UVS})
        scene = bpy.context.scene
        tree = getattr(scene, 'compositing_node_group', None) or scene.node_tree
        self.assertEqual(sum(n.bl_idname == 'CompositorNodeGlare' for n in tree.nodes), 1)


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(GltfTest))
    if not result.wasSuccessful():
        raise SystemExit(1)

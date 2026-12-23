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

import bpy

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location(
    "open_brush_importer", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
addon = importlib.util.module_from_spec(spec)
sys.modules["open_brush_importer"] = addon
spec.loader.exec_module(addon)

INK = "f5c336cf-5108-4b40-ade9-c687504385ab"     # width changes with pressure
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
        blob = struct.pack("<IiB", mode, len(values), present) + b"".join(bytes(c) for c in values if c)
        mask |= 0x10000
        ext += struct.pack("<I", len(blob)) + blob
    data = struct.pack("<i4ffII", brush, *color, size, mask, 3) + ext + struct.pack("<i", len(points))
    for i, (position, orientation, pressure) in enumerate(points):
        data += struct.pack("<8fI", *position, *orientation, pressure, i * 10)
    return data


def write_tilt(path, strokes, layers=None):
    metadata = {"BrushIndex": [INK, PETAL], "EnvironmentPreset": INK}
    if layers is not None:
        metadata["Layers"] = layers
    with open(path, "wb") as f:
        f.write(struct.pack("<4sHHII", b"tilT", 16, 1, 0, 0))
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("metadata.json", json.dumps(metadata))
            z.writestr("data.sketch", struct.pack("<3IIi", 3312887245, 6, 0, 0, len(strokes)) + b"".join(strokes))


def line(orientation=IDENTITY, count=3):
    return [((i, 2, 3), orientation, 0.5) for i in range(count)]


class ImportTest(unittest.TestCase):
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

    def load(self, *args, **kwargs):
        write_tilt(self.path, *args, **kwargs)
        self.assertEqual(bpy.ops.import_scene.tilt(filepath=self.path), {'FINISHED'})
        return bpy.context.object

    def drawing(self, ob, layer=0):
        return ob.data.layers[layer].frames[0].drawing

    def assertVector(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=5)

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


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(ImportTest))
    if not result.wasSuccessful():
        raise SystemExit(1)

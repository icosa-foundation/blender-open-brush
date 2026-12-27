"""Run with all three add-ons enabled in Blender 5.2: blender -b --python-exit-code 1 -P tests/test_stream.py."""

import json
import socketserver
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.parse import quote_plus
from urllib.request import urlopen

import bpy
import numpy as np

addon = next(m for n, m in sys.modules.items() if n.endswith('.openbrush_blender_connector'))
DOTS = '6a1cf9f9-032c-45ec-9b1d-a6680bee30f7'
INK = 'c0012095-3ffd-4040-8ee1-fc180d346eaa'


def commands(guid=DOTS, width=1.2):
    points = [[i * .3, 0, 0, 20, 30, 40, .5 + i / 80] for i in range(41)]
    return ['brush.type=' + guid, 'brush.size.set=0.5', f'brush.size.absolute={width}',
            'color.set.rgb=1,0.6,0.3', 'draw.stroke=' + json.dumps(points)[1:-1]]


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.scene = bpy.context.scene
        self.settings = self.scene.openbrush_settings
        self.settings.stroke_type = 'GREASE_PENCIL'
        self.settings.render_engine = 'CURRENT'
        self.assertIsNotNone(addon.importer())

    def clear_stream(self):
        for root in list(self.scene.objects):
            if root.get('openbrush_stream_target'):
                for ob in root.children:
                    bpy.data.objects.remove(ob, do_unlink=True)
                bpy.data.objects.remove(root, do_unlink=True)
                break

    def tearDown(self):
        self.clear_stream()

    def drain(self):
        addon.process_stroke_queue()
        self.assertFalse(self.settings.last_error, self.settings.last_error)
        self.assertTrue(addon.stroke_queue.empty())
        root, = [o for o in self.scene.objects if o.get('openbrush_stream_target')]
        return root

    def test_http_orientation_and_pressure(self):
        with socketserver.TCPServer(('127.0.0.1', 0), addon.RequestHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                for command in commands(INK):
                    with urlopen(f'http://127.0.0.1:{server.server_address[1]}/',
                                 data=quote_plus(command).encode(), timeout=3) as result:
                        self.assertEqual(result.status, 200)
            finally:
                server.shutdown()
                thread.join()
        root = self.drain()
        at = root.data.layers[0].frames[0].drawing.attributes
        normal, up = addon.gp_consumer_module.euler_to_forward_up(20, 30, 40)
        for name, expected in [('stroke_normal', normal), ('stroke_up', up)]:
            np.testing.assert_allclose(at[name].data[0].vector, expected, atol=1e-6)
        self.assertAlmostEqual(at['radius'].data[0].value, .03)
        self.assertAlmostEqual(at['radius'].data[-1].value, .06)
        self.assertAlmostEqual(at['open_brush_pressure'].data[0].value, .5)

    def test_choices_and_repeated_batches(self):
        api = addon.importer().pipeline
        for attr, choices in [('stroke_type', api.GEOMETRIES), ('render_engine', api.ENGINES)]:
            self.assertEqual(set(self.settings.bl_rna.properties[attr].enum_items.keys()),
                             {key for key, *_ in choices})
        for geometry, *_ in api.GEOMETRIES:
            for engine, *_ in api.ENGINES:
                with self.subTest(geometry=geometry, engine=engine):
                    self.settings.stroke_type = geometry
                    self.settings.render_engine = engine
                    expected = self.scene.render.engine if engine == 'CURRENT' else engine
                    for width in (1.2, .4):
                        for cmd in commands(width=width):
                            addon.stroke_queue.put(cmd)
                        root = self.drain()
                    self.assertEqual(self.scene.render.engine, expected)
                    if geometry == 'GREASE_PENCIL':
                        at = root.data.layers[0].frames[0].drawing.attributes
                        for i, width in enumerate((1.2, .4)):
                            size = at['open_brush_size'].data[i].value
                            scale = at['open_brush_scale'].data[i].value
                            self.assertAlmostEqual(size * scale, width, places=6)
                    else:
                        self.assertEqual(len(root.children), 2)
                        for ob in root.children:
                            self.assertEqual(ob.type, geometry)
                            if geometry == 'MESH':
                                self.assertEqual(ob.data['open_brush_guid'], DOTS)
                                self.assertEqual(ob.modifiers[0].show_render, expected != 'OPENBRUSH')
                                self.assertEqual(ob.active_material.displacement_method, 'BOTH')
                    self.clear_stream()

    def test_scaled_particle_spacing(self):
        dimensions = addon.import_stroke_consumer.stroke_dimensions
        for scale in (.25, 1., 10.):
            size, actual = dimensions(DOTS, 1., .8 * scale)
            self.assertAlmostEqual(size, .8)
            self.assertAlmostEqual(actual, scale)
        # Playback sends a scaled slider for the café grid.
        size, scale = dimensions(DOTS, 10., 8.)
        self.assertAlmostEqual(size, .8)
        self.assertAlmostEqual(scale, 10.)

    def test_standalone(self):
        with patch.object(addon, 'importer', return_value=None):
            self.assertIsInstance(addon.get_stroke_consumer(), addon.GreasePencilStrokeConsumer)
            self.settings.stroke_type = 'CURVE'
            self.assertIsInstance(addon.get_stroke_consumer(), addon.CurveStrokeConsumer)


if __name__ == '__main__':
    result = unittest.main(argv=['test_stream'], exit=False, verbosity=2).result
    if not result.wasSuccessful():
        raise SystemExit(1)

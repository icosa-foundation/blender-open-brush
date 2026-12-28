"""Run with: blender -b --factory-startup --python-exit-code 1 -P tests/test_stream.py"""

import importlib.util
import json
import math
import socketserver
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote_plus
from urllib.request import urlopen

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True


def load_addon(name, folder):
    spec = importlib.util.spec_from_file_location(name, folder / "__init__.py", submodule_search_locations=[str(folder)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    module.register()
    return module


engine_addon = load_addon("open_brush_blender", ROOT.parent / "open_brush_blender")
root_addon = load_addon("open_brush_importer", ROOT)
root_addon._has_wgpu = lambda: True  # Nothing is rendered here
addon = root_addon.live_painting
DOTS = '6a1cf9f9-032c-45ec-9b1d-a6680bee30f7'
INK = 'c0012095-3ffd-4040-8ee1-fc180d346eaa'


def commands(guid=DOTS, width=1.2):
    points = [[i * .3, 0, 0, 20, 30, 40, .5 + i / 80] for i in range(41)]
    return ['brush.type=' + guid, 'brush.size.set=0.5', f'brush.size.absolute={width}',
            'color.set.rgb=1,0.6,0.3', 'draw.stroke=' + json.dumps(points)[1:-1]]


def euler_to_forward_up(rx, ry, rz):
    """Convert Unity Euler angles (degrees, applied Z, X, Y) to forward and up vectors in Blender's space."""
    sx, cx = math.sin(math.radians(rx)), math.cos(math.radians(rx))
    sy, cy = math.sin(math.radians(ry)), math.cos(math.radians(ry))
    sz, cz = math.sin(math.radians(rz)), math.cos(math.radians(rz))
    forward = (cx * sy, -sx, cx * cy)
    up = (-sz * cy + cz * sx * sy, cz * cx, sz * sy + cz * sx * cy)
    return (forward[0], forward[2], forward[1]), (up[0], up[2], up[1])


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.scene = bpy.context.scene
        self.settings = self.scene.openbrush_settings
        self.settings.stroke_type = 'GREASE_PENCIL'
        self.settings.render_engine = 'CURRENT'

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
        normal, up = euler_to_forward_up(20, 30, 40)
        for name, expected in [('stroke_normal', normal), ('stroke_up', up)]:
            np.testing.assert_allclose(at[name].data[0].vector, expected, atol=1e-6)
        self.assertAlmostEqual(at['radius'].data[0].value, .03)
        self.assertAlmostEqual(at['radius'].data[-1].value, .06)
        self.assertAlmostEqual(at['open_brush_pressure'].data[0].value, .5)

    def test_choices_and_repeated_batches(self):
        api = root_addon.pipeline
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
                        self.assertFalse(root.use_grease_pencil_lights)
                        at = root.data.layers[0].frames[0].drawing.attributes
                        # Dots are half see-through, but keep their full color
                        self.assertTrue(all(v.color[3] == 1 for v in at['vertex_color'].data))
                        self.assertTrue(all(v.value == .5 for v in at['opacity'].data))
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
        dimensions = addon.stroke_consumer.stroke_dimensions
        for scale in (.25, 1., 10.):
            size, actual = dimensions(DOTS, 1., .8 * scale)
            self.assertAlmostEqual(size, .8)
            self.assertAlmostEqual(actual, scale)
        # Playback sends a scaled slider for the café grid.
        size, scale = dimensions(DOTS, 10., 8.)
        self.assertAlmostEqual(size, .8)
        self.assertAlmostEqual(scale, 10.)

    def test_minimal_json_and_full_post(self):
        wire = addon.stroke_wire
        from urllib.request import Request
        minimal = dict(brush="Ink", size=.5, color=[1, 0, 0], points=[[0, 0, 0], [1, 0, 0], [2, 1, 0]])
        with socketserver.TCPServer(('127.0.0.1', 0), addon.RequestHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/"
                request = Request(url, data=json.dumps(minimal).encode(),
                                  headers={'Content-Type': 'application/json; charset=utf-8'})
                with urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                stroke = wire.decode(json.dumps(minimal).encode(), wire.JSON)[0].stroke()
                stroke.color = (1., 0., 0., .75)
                stroke.scale = 10.
                stroke.seed = -314
                stroke.timestamps[:] = [0, 200, 4000000000]
                for binary in (True, False):
                    self.assertEqual(wire.post_stroke(url, stroke, binary=binary, compress=True), 200)
            finally:
                server.shutdown()
                thread.join()
        gp = self.drain()
        self.assertEqual(gp.data.materials[0].openbrush.brush, 'Ink')
        at = gp.data.layers[0].frames[0].drawing.attributes
        for name, expected in [('seed', [0, -314, -314]), ('alpha', [1, .75, .75]), ('scale', [1, 10, 10])]:
            self.assertEqual([v.value for v in at['open_brush_' + name].data], expected)
        times = [v.value % 2**32 for v in at['open_brush_time_ms'].data]
        self.assertEqual(times, [0, 16, 32] + [0, 200, 4000000000] * 2)

    def test_binary_layout_and_validation(self):
        wire = addon.stroke_wire
        minimal = dict(brush=DOTS, size=.5, color=[1, 0, 0], points=[[0, 0, 0], [1, 2, 3, .25]])
        stroke = wire.decode(json.dumps(minimal).encode(), wire.JSON)[0].stroke()
        data = wire.encode(stroke, binary=True, sequence=7)
        self.assertEqual(len(data), 56 + 36 * 2)
        self.assertEqual(data[:12], bytes.fromhex('4f425331 07000000 f9f91c6a'))
        a, b = wire.decode(data + data, wire.BINARY)
        self.assertEqual(a.brush, DOTS)
        self.assertEqual(b.points['pressure'][-1], .25)
        for bad in (data[:-1], data + data[:20], b'OBS2' + data[4:], data[:52] + b'\\xff' * 4 + data[56:]):
            with self.assertRaises(ValueError):
                wire.decode(bad, wire.BINARY)
        for value in (float('nan'), float('inf'), -1):
            with self.assertRaises(ValueError):
                wire.decode(json.dumps(dict(minimal, size=value)).encode(), wire.JSON)

    def test_negotiation(self):
        from types import SimpleNamespace
        prefs = SimpleNamespace(stroke_format='AUTO', callback_host='localhost', compress_strokes=True)
        with patch('urllib.request.urlopen') as get:
            reply = get.return_value.__enter__.return_value
            reply.read.return_value = b'unknown query'
            self.assertEqual(addon.registration_command('http://localhost', prefs)[1], 'TEXT')
            reply.read.return_value = b'OBS1'
            cmd, fmt = addon.registration_command('http://localhost', prefs)
            self.assertEqual(fmt, 'BINARY')
            self.assertTrue(cmd.endswith(',true'))
            prefs.stroke_format = 'JSON'
            prefs.compress_strokes = False
            cmd, fmt = addon.registration_command('http://localhost', prefs)
            self.assertTrue(cmd.startswith('listenfor.strokes.json='))
            self.assertTrue(cmd.endswith(',false'))
            prefs.stroke_format = 'TEXT'
            get.reset_mock()
            self.assertEqual(addon.registration_command('http://localhost', prefs)[1], 'TEXT')
            get.assert_not_called()

    def test_leaves_live_painting_to_the_old_connector(self):
        with patch.object(addon, 'old_connector_enabled', return_value=True):
            root_addon.unregister()
            self.addCleanup(lambda: (root_addon.unregister(), root_addon.register()))
            root_addon.register()
            self.assertFalse(hasattr(bpy.types.Scene, 'openbrush_settings'))
            self.assertFalse(bpy.app.timers.is_registered(addon.process_stroke_queue))
            self.assertTrue(hasattr(bpy.types, 'IMPORT_SCENE_OT_tilt'))
            root_addon.unregister()
            root_addon.register()


if __name__ == '__main__':
    result = unittest.main(argv=['test_stream'], exit=False, verbosity=2).result
    if not result.wasSuccessful():
        raise SystemExit(1)

"""Run with: blender -b --factory-startup --python-exit-code 1 -P tests/test_materials_build.py"""

import sys
import tempfile
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

from open_brush_materials import brushes, build
from open_brush_materials.glow import add_glow
from open_brush_materials.expr import srgb_to_linear


def square(color=(1, 1, 1, 1)):
    """A 2 m square facing up, with the attributes brushes use."""
    mesh = bpy.data.meshes.new("Square")
    corners = [(-1, -1, 0), (1, -1, 0), (-1, 1, 0), (1, 1, 0)]
    mesh.from_pydata(corners, [], [(0, 1, 3, 2)])
    colors = mesh.color_attributes.new(name="Col", type='FLOAT_COLOR', domain='POINT')
    uvs = mesh.uv_layers.new(name="UVMap")
    for i in range(4):
        colors.data[i].color = color
    for loop in mesh.loops:
        x, y, _ = corners[loop.vertex_index]
        uvs.data[loop.index].uv = ((x + 1) / 2, (y + 1) / 2)
    for name in ("texcoord0", "texcoord1", "normal_data"):
        mesh.attributes.new(name, 'FLOAT_VECTOR', 'POINT')
    ob = bpy.data.objects.new("Square", mesh)
    bpy.context.collection.objects.link(ob)
    return ob


class BuildTest(unittest.TestCase):
    def setUp(self):
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob)
        camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        camera.location.z = 5
        bpy.context.collection.objects.link(camera)
        bpy.context.scene.camera = camera

    def test_every_brush(self):
        for name in brushes.load_brushes():
            with self.subTest(name):
                material = build.get_material(name)
                self.assertIs(build.get_material(name), material)
                trees = [material.node_tree]
                if motion := build.get_motion(name):
                    self.assertIs(build.get_motion(name), motion)
                    trees.append(motion)
                for tree in trees:
                    self.assertTrue(all(link.is_valid for link in tree.links))

    def test_apply(self):
        ob = square()
        for _ in range(2):
            self.assertTrue(build.apply_brush(ob, "Electricity"))
            self.assertEqual((len(ob.data.materials), len(ob.modifiers)), (1, 1))
        # It's drawn three times
        self.assertEqual(len(ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices), 12)
        self.assertTrue(build.apply_brush(ob, "OilPaint"))
        self.assertEqual((ob.data.materials[0].name, len(ob.modifiers)), ("OpenBrush_OilPaint", 0))
        self.assertFalse(build.apply_brush(ob, "Nonsense"))

    def render(self, size=8, engine='CYCLES'):
        """Pixels of the render, as rows of (red, green, blue, alpha)."""
        scene = bpy.context.scene
        scene.render.engine = engine
        scene.cycles.samples = 1
        scene.cycles.use_denoising = False
        scene.render.resolution_x = scene.render.resolution_y = size
        scene.view_settings.view_transform = 'Standard'
        with tempfile.TemporaryDirectory() as folder:
            scene.render.filepath = str(Path(folder) / "render.png")
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(scene.render.filepath)
            pixels = image.pixels[:]
            bpy.data.images.remove(image)
        return [[pixels[4 * (y * size + x):][:4] for x in range(size)] for y in range(size)]

    def test_eevee_billboard(self):
        # The evaluated XZ plane is edge-on from above. Only displacement
        # can make this dot visible without a camera dependency on the mesh.
        from mathutils import Vector
        scene = bpy.context.scene
        self.addCleanup(setattr, scene.eevee, 'taa_render_samples', scene.eevee.taa_render_samples)
        scene.eevee.taa_render_samples = 4
        ob = square()
        build.apply_brush(ob, 'Dots')
        group = ob.modifiers[0].node_group
        self.assertFalse(any(n.bl_idname == 'GeometryNodeInputActiveCamera' for n in group.nodes))
        self.assertGreaterEqual(ob.active_material.max_vertex_displacement, 2.8)

        def capture(location):
            scene.camera.location = location
            scene.camera.rotation_euler = (-Vector(location)).to_track_quat('-Z', 'Y').to_euler()
            return self.render(32, 'BLENDER_EEVEE' if bpy.app.version >= (5, 0, 0) else 'BLENDER_EEVEE_NEXT')
        for location in [(0, 0, 5), (5, 0, 0), (0, -5, 0)]:
            pixels = capture(location)
            self.assertGreater(pixels[16][16][0], pixels[0][0][0] + 0.4)
        # The starting plane is entirely outside the right edge of the frame.
        # Its displaced tip should still be visible.
        ob.location.y = 1.85  # The frame ends at 1.8 m with a 50 mm lens.
        edge = capture((5, 0, 0))
        self.assertGreater(max(p[0] for p in edge[16]), edge[0][0][0] + 0.05)
        ob.location.y = 0
        # An opaque surface between the eye and the displaced quad still occludes it.
        blocker = square()
        blocker.location.z = 2
        self.assertLess(capture((0, 0, 5))[16][16][0], 0.4)

    def test_glow(self):
        scene = bpy.data.scenes.new("Glow")
        self.addCleanup(bpy.data.scenes.remove, scene)
        with bpy.context.temp_override(scene=scene):
            self.assertTrue(add_glow(scene))
            self.assertFalse(add_glow(scene))
        tree = getattr(scene, 'compositing_node_group', None) or scene.node_tree
        glare, = (n for n in tree.nodes if n.bl_idname == 'CompositorNodeGlare')
        source = glare.inputs['Image'].links[0].from_node
        while source.bl_idname == 'NodeReroute':
            source = source.inputs[0].links[0].from_node
        self.assertEqual(source.bl_idname, 'CompositorNodeRLayers')
        self.assertIn(glare.outputs['Image'].links[0].to_node.bl_idname, ('CompositorNodeComposite', 'NodeGroupOutput'))

        # Goes after whatever is there already
        tree.nodes.remove(glare)
        final = next(n for n in tree.nodes if n.bl_idname in ('CompositorNodeComposite', 'NodeGroupOutput')).inputs[0]
        blur = tree.nodes.new('CompositorNodeBlur')
        tree.links.new(blur.outputs[0], final)
        self.assertTrue(add_glow(scene))
        self.assertEqual(final.links[0].from_node.inputs['Image'].links[0].from_node, blur)

    def test_glow_spreads_color(self):
        ob = square((0, 0, 1, 1))
        ob.scale = (0.2, 0.2, 0.2)
        self.assertTrue(build.apply_brush(ob, "Light"))
        scene = bpy.context.scene
        scene.world = bpy.data.worlds.new("Black")
        scene.world.color = (0, 0, 0)
        if scene.world.node_tree:
            for node in scene.world.node_tree.nodes:
                if node.type == 'BACKGROUND':
                    node.inputs[0].default_value = (0, 0, 0, 1)
        before = self.render(64)[32][26]
        add_glow(scene)
        after = self.render(64)[32][26]
        self.assertLess(max(before[:3]), 0.01)
        self.assertGreater(after[2], 0.03)
        self.assertGreater(after[2], 2 * after[0])

    def test_dark(self):
        """Multiplies what's behind by its color, faded to a third, once for each side of the stroke."""
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, 'world', scene.world)
        scene.world = bpy.data.worlds.new("White")
        scene.world.use_nodes = True
        scene.world.node_tree.nodes['Background'].inputs[0].default_value = (1, 1, 1, 1)
        expected = [(1 + (x - 1) * 0.33) ** 2 for x in (1, 0.5, 0)]
        ob = square((1, srgb_to_linear(0.5), 0, 1))
        self.assertTrue(build.apply_brush(ob, "Dark"))
        for engine in ('CYCLES', 'BLENDER_EEVEE' if bpy.app.version >= (5, 0, 0) else 'BLENDER_EEVEE_NEXT'):
            with self.subTest(engine):
                for actual, value in zip(self.render(engine=engine)[4][4][:3], expected):
                    self.assertAlmostEqual(actual, value, delta=0.02)

    def test_diamond(self):
        """Almost clear face on, and bright where it's nearly edge on."""
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, 'world', scene.world)
        scene.world = bpy.data.worlds.new("Black")
        scene.world.use_nodes = True
        scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0, 0, 0, 1)
        for name in ("DiamondHull", "DiamondMembrane"):
            for engine in ('CYCLES', 'BLENDER_EEVEE' if bpy.app.version >= (5, 0, 0) else 'BLENDER_EEVEE_NEXT'):
                with self.subTest(name=name, engine=engine):
                    ob = square()
                    ob.scale = (100, 100, 100)
                    self.assertTrue(build.apply_brush(ob, name))
                    self.assertLess(max(self.render(engine=engine)[4][4][:3]), 0.1)
                    ob.rotation_euler.x = 1.5
                    self.assertGreater(max(self.render(engine=engine)[4][4][:3]), 0.9)
                    bpy.data.objects.remove(ob)

    def test_color(self):
        """An unlit brush shows exactly the color that was painted."""
        painted = (0.2, 0.5, 0.8)
        self.assertTrue(build.apply_brush(square((*map(srgb_to_linear, painted), 1)), "UnlitHull"))
        pixel = self.render()[4][4]
        for actual, expected in zip(pixel[:3], painted):
            self.assertAlmostEqual(actual, expected, delta=0.01)


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(BuildTest))
    if not result.wasSuccessful():
        raise SystemExit(1)

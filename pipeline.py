"""Shared creation API for .tilt layers and live batches of SketchStroke objects."""

import bpy
import numpy as np

from .brush_meshes import BrushLibrary, create_meshes, find_render_engine_package
from .grease_pencil import append_drawing, convert_stroke, create_grease_pencil
from .brush_mappings import assign_render_engine_brush
from .grease_pencil_strokes import new_grease_pencil, new_grease_pencil_object
from .sketch import Layer, SketchStroke
from .steps import run_steps

GEOMETRIES = (
    ('GREASE_PENCIL', "Grease Pencil", "Editable strokes with recorded brush data"),
    ('MESH', "Mesh", "Brush geometry. Requires the Open Brush Render Engine add-on"),
    ('CURVE', "Curves", "Editable 3D poly splines with variable radius"),
)
EEVEE = 'BLENDER_EEVEE' if bpy.app.version >= (5, 0, 0) else 'BLENDER_EEVEE_NEXT'
ENGINES = (
    ('CURRENT', "Keep Current", "Leave the scene's render engine unchanged"),
    (EEVEE, "EEVEE", "Use Blender's real-time renderer"),
    ('CYCLES', "Cycles", "Use Blender's path tracer"),
    ('OPENBRUSH', "Open Brush", "Use the Open Brush add-on and wgpu for brush shaders"),
)
STREAM_KEY = "openbrush_stream_target"
BEVEL_DEPTH = 0.025  # Matches the Open Brush renderer's default curve radius.


class MeshesUnavailable(Exception):
    pass


def mesh_library():
    package = find_render_engine_package()
    if package is None:
        raise MeshesUnavailable("Mesh needs the Open Brush Render Engine add-on")
    try:
        return BrushLibrary(package)
    except ModuleNotFoundError as e:
        if e.name != package + ".openbrush.replay":
            raise
        raise MeshesUnavailable("This version of the Open Brush Render Engine add-on can't make meshes. Install the one from the Open Brush add-on's guide") from e


def _curves(context, name, layers, target):
    root = target
    if root is None:
        root = bpy.data.objects.new(name, None)
        context.collection.objects.link(root)
    materials = {}
    for layer in layers:
        for stroke in layer.strokes:
            data = convert_stroke(stroke, layer)
            curve = bpy.data.curves.new("OpenBrushStroke", 'CURVE')
            curve.dimensions = '3D'
            curve.bevel_depth = BEVEL_DEPTH
            curve.bevel_resolution = 4
            spline = curve.splines.new('POLY')
            spline.points.add(len(data.positions) - 1)
            coords = np.column_stack((data.positions, np.ones(len(data.positions))))
            spline.points.foreach_set("co", coords.astype(np.float32).ravel())
            spline.points.foreach_set("radius", (data.radii / BEVEL_DEPTH).astype(np.float32))
            # A legacy curve has one material per spline. Keep different stroke
            # colours distinct even when they use the same brush.
            color = (*data.colors[0], 1.0)
            key = (stroke.brush_guid, tuple(color))
            mat = materials.get(key)
            if mat is None:
                mat = bpy.data.materials.new("OpenBrushCurve")
                mat.use_nodes = True
                mat.diffuse_color = color
                bsdf = mat.node_tree.nodes.get('Principled BSDF')
                bsdf.inputs['Base Color'].default_value = color
                bsdf.inputs['Emission Color'].default_value = color
                bsdf.inputs['Emission Strength'].default_value = 0.5
                assign_render_engine_brush(mat, stroke.brush_guid)
                materials[key] = mat
            curve.materials.append(mat)
            ob = bpy.data.objects.new(curve.name, curve)
            ob.parent = root
            ob.hide_viewport = ob.hide_render = not layer.visible
            root.users_collection[0].objects.link(ob)
    return root


def create_strokes(*args, **kwargs):
    """Return the root and counts of empty and substituted strokes."""
    return run_steps(create_strokes_steps(*args, **kwargs))


def create_strokes_steps(context, name, layers, geometry, *, timing=None, open_brush=False,
                         additive_boost=None, live=False, target=None):
    """Like create_strokes, but yields progress from 0 to 1."""
    if geometry == 'MESH':
        return (yield from create_meshes(context, name, layers, mesh_library(), timing, open_brush,
                                         live=live, target=target, additive_boost=additive_boost))
    if geometry == 'CURVE':
        return _curves(context, name, layers, target), 0, 0
    if geometry != 'GREASE_PENCIL':
        raise ValueError(f"Unknown stroke geometry {geometry}")
    if not live:
        return create_grease_pencil(context, name, layers, timing), 0, 0
    layer, = layers
    if target is None:
        target = new_grease_pencil_object(name, new_grease_pencil(name))
        context.collection.objects.link(target)
    gp = target.data
    gp_layer = gp.layers[0] if gp.layers else gp.layers.new(layer.name)
    number = context.scene.frame_current
    frame = next((f for f in gp_layer.frames if f.frame_number == number), None)
    if frame is None:
        frame = gp_layer.frames.new(number)
    append_drawing(gp, frame.drawing, layer)
    gp.update_tag()
    return target, 0, 0


def stream_strokes(context, strokes, geometry, engine, additive_boost=0.0):
    """Append only this batch, preserving edits to earlier strokes and the scene's lighting."""
    from . import engine_error
    if engine == 'CURRENT':
        engine = context.scene.render.engine
    error = engine_error(geometry, engine)
    if error:
        raise MeshesUnavailable(error)
    layer = Layer("OpenBrushLayer")
    layer.strokes = strokes
    # Mesh topology and modifiers differ for native and WGSL rendering.
    key = engine if geometry == 'MESH' else geometry
    target = next((o for o in context.scene.objects if o.get(STREAM_KEY)
                   and o.get("openbrush_stream_mode", o.type) == key
                   and o.type == ('GREASEPENCIL' if geometry == 'GREASE_PENCIL' else 'EMPTY')), None)
    root, empty, substitutes = create_strokes(
        context, "OpenBrushGP" if geometry == 'GREASE_PENCIL' else "Open Brush Stream",
        [layer], geometry, open_brush=engine == 'OPENBRUSH', live=True, target=target,
        additive_boost=additive_boost if engine == EEVEE else None)
    root[STREAM_KEY] = True
    root["openbrush_stream_mode"] = key
    if context.scene.render.engine != engine:
        context.scene.render.engine = engine
    return root, empty, substitutes

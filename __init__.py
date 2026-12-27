"""Import Open Brush and Tilt Brush sketches (.tilt) as Grease Pencil or meshes."""

import importlib.util
import struct
import zipfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .additive import MAX_BOOST, boost_additive
from .brush_meshes import RENDER_ENGINE, find_render_engine_package
from .gltf import OpenBrushGltfSettings, draw_import, glTF2ImportUserExtension  # Blender's glTF importer uses these
from .importer import MeshesUnavailable, import_tilt
from .shared.open_brush_materials.glow import add_glow
from .shared.tilt import BadTilt


EEVEE = 'BLENDER_EEVEE' if bpy.app.version >= (5, 0, 0) else 'BLENDER_EEVEE_NEXT'


def _has_wgpu():
    return importlib.util.find_spec("wgpu") is not None


class IMPORT_SCENE_OT_tilt(bpy.types.Operator, ImportHelper):
    """Import the brush strokes from an Open Brush or Tilt Brush sketch"""
    bl_idname = "import_scene.tilt"
    bl_label = "Import Open Brush"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".tilt"
    filter_glob: StringProperty(default="*.tilt", options={'HIDDEN'})
    import_as: EnumProperty(
        name="Import As",
        items=[
            ('GREASE_PENCIL', "Grease Pencil", "Strokes that can be edited, or rendered with the Open Brush Render Engine"),
            ('MESH', "Mesh", "The real shape of each brush. "
                             "Needs the Open Brush Render Engine add-on to be enabled"),
        ],
        default='GREASE_PENCIL',
    )
    playback: EnumProperty(
        name="Stroke Playback",
        items=[
            ('OFF', "Off", "Show the whole drawing"),
            ('FIT', "Fit Frame Range", "Scale the recorded drawing times to the scene frame range"),
            ('REALTIME', "Recorded Timing", "Use recorded times and extend the scene end as needed"),
        ],
        default='OFF',
    )
    use_models: BoolProperty(
        name="Models", description="Load referenced models as linked collection instances", default=True,
    )
    use_images: BoolProperty(
        name="Images", description="Import reference images as textured planes", default=True,
    )
    use_text: BoolProperty(
        name="Text", description="Create editable Blender text from text widgets", default=True,
    )
    media_library: StringProperty(
        name="Media Library", subtype='DIR_PATH',
        description="Folder containing Models and Images. Leave blank for the sketch's or user's Media Library",
    )
    use_sky: BoolProperty(
        name="Import Sky",
        description="Use the sketch's sky gradient as the scene World",
        default=True,
    )
    use_lights: BoolProperty(
        name="Import Lights",
        description="Import lights, ambient color and sky from the sketch or its environment preset. "
                    "This affects the whole scene and leaves existing lights in place",
        default=True,
    )
    use_paths: BoolProperty(
        name="Camera Paths",
        description="Animate cameras from the start frame and activate the first path",
        default=False,
    )
    use_camera: BoolProperty(
        name="Thumbnail Camera",
        description="Add and activate the saved thumbnail camera, assuming an 80 degree vertical field of view",
        default=False,
    )
    use_fog: BoolProperty(
        name="Fog",
        description="Add depth fog to the scene compositor using the sketch's environment settings",
        default=False,
    )
    additive_boost: FloatProperty(
        name="Additive Boost",
        description="Brighten additive brushes to approximate Open Brush overlaps. "
                    "Can overbrighten strokes on black. Adjust on the imported root object",
        min=0, max=MAX_BOOST, default=0,
    )
    use_glow: BoolProperty(
        name="Glow",
        description="Make bright brushes glow, by adding a Glare node to this scene's compositing. "
                    "This affects everything in the scene",
        default=False,
    )
    render_engine: EnumProperty(
        name="Render Engine",
        items=[
            ('CURRENT', "Keep Current", "Leave the scene's render engine unchanged"),
            (EEVEE, "EEVEE", "Use Blender's real-time renderer"),
            ('CYCLES', "Cycles", "Use Blender's path tracer"),
            (RENDER_ENGINE, "Open Brush", "Use the Open Brush add-on and wgpu for brush shaders"),
        ],
        default='CURRENT',
        description="Choose the render engine for the entire scene",
    )
    # Existing Python callers passed this flag before the engine menu was added.
    use_render_engine: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def _engine(self, context):
        if self.render_engine != 'CURRENT':
            return self.render_engine
        return RENDER_ENGINE if self.use_render_engine else context.scene.render.engine

    def draw(self, context):
        available = find_render_engine_package() is not None
        self.layout.prop(self, "import_as")
        self.layout.prop(self, "render_engine")
        open_brush = self._engine(context) == RENDER_ENGINE
        if (self.import_as == 'MESH' or open_brush) and not available:
            self.layout.label(text="Enable the Open Brush Render Engine add-on", icon='ERROR')
        elif open_brush and not _has_wgpu():
            self.layout.label(text="Install wgpu in Open Brush preferences", icon='ERROR')
        if self.import_as == 'MESH':
            self.layout.prop(self, "use_lights")
            self.layout.prop(self, "use_fog")
            if self._engine(context) == EEVEE:
                self.layout.prop(self, "additive_boost", slider=True)
            self.layout.prop(self, "use_glow")
        elif open_brush:
            self.layout.prop(self, "use_lights", text="Ambient and Directional Lights")
            self.layout.prop(self, "use_sky")

        self.layout.prop(self, "playback")
        self.layout.prop(self, "use_camera")
        self.layout.prop(self, "use_paths")
        self.layout.prop(self, "use_models")
        self.layout.prop(self, "use_images")
        self.layout.prop(self, "use_text")
        if self.use_models or self.use_images or self.use_text:
            self.layout.prop(self, "media_library")

    def execute(self, context):
        engine = self._engine(context)
        if engine == RENDER_ENGINE:
            if not find_render_engine_package():
                self.report({'ERROR'}, "Enable the Open Brush Render Engine add-on")
                return {'CANCELLED'}
            if not _has_wgpu():
                self.report({'ERROR'}, "Install wgpu in the Open Brush Render Engine preferences")
                return {'CANCELLED'}
        if engine == 'CYCLES' and not hasattr(context.scene, "cycles"):
            self.report({'ERROR'}, "Enable the Cycles render engine")
            return {'CANCELLED'}
        try:
            result = import_tilt(context, self.filepath, as_mesh=self.import_as == 'MESH',
                                 open_brush=engine == RENDER_ENGINE, use_lights=self.use_lights, use_sky=self.use_sky,
                                 use_camera=self.use_camera, use_fog=self.use_fog,
                                 use_models=self.use_models, use_images=self.use_images,
                                 playback=self.playback, use_paths=self.use_paths, use_text=self.use_text, media_library=self.media_library)
        except MeshesUnavailable as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        except (BadTilt, zipfile.BadZipFile, OSError, KeyError, ValueError, struct.error) as e:
            self.report({'ERROR'}, f"Couldn't read {self.filepath}: {e}")
            return {'CANCELLED'}

        if self.import_as == 'MESH' and engine == EEVEE and self.additive_boost:
            boost_additive(result.object, self.additive_boost)
        if context.mode == 'OBJECT':
            for ob in context.selected_objects:
                ob.select_set(False)
            result.object.select_set(True)
            context.view_layer.objects.active = result.object
        if engine != context.scene.render.engine:
            context.scene.render.engine = engine
        if self.import_as == 'MESH' and self.use_glow:
            add_glow(context.scene)

        message = f"Imported {result.stroke_count} strokes"
        if result.skipped_count:
            message += f", skipped {result.skipped_count} that were empty or damaged"
        if result.substitute_count:
            message += f", used a substitute for {result.substitute_count} with unknown brushes"
        if result.missing:
            message += f", missing or unsupported assets ({len(result.missing)}): " + ", ".join(result.missing[:3])
        warn = result.skipped_count or result.substitute_count or result.missing
        self.report({'WARNING' if warn else 'INFO'}, message)
        return {'FINISHED'}


def _menu_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_tilt.bl_idname, text="Open Brush (.tilt)")


def register():
    bpy.utils.register_class(OpenBrushGltfSettings)
    bpy.types.WindowManager.open_brush_gltf = PointerProperty(type=OpenBrushGltfSettings)
    bpy.utils.register_class(IMPORT_SCENE_OT_tilt)
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_tilt)
    del bpy.types.WindowManager.open_brush_gltf
    bpy.utils.unregister_class(OpenBrushGltfSettings)

"""Open Brush in Blender: import sketches (.tilt and glTF), or receive strokes as they are painted."""

import importlib.util
import struct
import zipfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import live_painting, saved_settings
from .pipeline import GEOMETRIES, ENGINES, EEVEE
from .additive import MAX_BOOST
from .brush_meshes import RENDER_ENGINE, find_render_engine_package
from .gltf import OpenBrushGltfSettings, draw_import, glTF2ImportUserExtension  # Blender's glTF importer uses these
from .importer import MeshesUnavailable, import_tilt, import_tilt_steps
from .open_brush_materials.glow import add_glow
from .shared.tilt import BadTilt
from .steps import run_steps


INSTALL_GUIDE = "https://github.com/icosa-foundation/blender-open-brush#install"


def engine_error(geometry, engine):
    if (geometry == 'MESH' or engine == RENDER_ENGINE) and not find_render_engine_package():
        return "Needs the Open Brush Render Engine add-on"
    if engine == RENDER_ENGINE and not _has_wgpu():
        return "Open Brush Render Engine is missing GPU support"
    if engine == 'CYCLES' and not hasattr(bpy.context.scene, "cycles"):
        return "Enable the Cycles render engine"
    return ""


def draw_engine_error(layout, geometry, engine):
    """Say what's missing and link to how to install it. Returns whether anything was."""
    error = engine_error(geometry, engine)
    if error:
        col = layout.column(align=True)
        col.label(text=error, icon='ERROR')
        if engine != 'CYCLES' or not find_render_engine_package():
            col.operator("wm.url_open", text="How to Install", icon='URL').url = INSTALL_GUIDE
    return bool(error)


def _has_wgpu():
    return importlib.util.find_spec("wgpu") is not None


class ImportFailed(RuntimeError):
    pass


class TiltOptions:
    """The import options, how to draw them and how to import with them."""
    import_as: EnumProperty(
        name="Import As",
        items=GEOMETRIES,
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
        description="Use the sketch's background gradient as the scene World",
        default=True,
    )
    use_lights: BoolProperty(
        name="Import Lights",
        description="Import lights and ambient color from the sketch or its environment preset. "
                    "This affects the whole scene and leaves existing lights in place",
        default=True,
    )
    # Off by default, unlike for meshes, which need them to look like the sketch
    use_stroke_lights: BoolProperty(
        name="Import Lights",
        description="Import lights and ambient color for Grease Pencil and Curves. This affects the whole scene, "
                    "but not the colors of Grease Pencil strokes, and leaves existing lights in place",
        default=False,
    )
    use_stroke_sky: BoolProperty(
        name="Import Sky",
        description="Use the sketch's background gradient as the scene World, for Grease Pencil and Curves",
        default=False,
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
    transparent_bounces: IntProperty(
        name="Transparent Bounces",
        description="How many see-through surfaces Cycles looks through before showing black. This affects the whole "
                    "scene. Raise it if parts of a sketch are missing, or lower it to render faster",
        min=0, soft_max=256, max=1024, default=128,
    )
    use_glow: BoolProperty(
        name="Glow",
        description="Make bright brushes glow, by adding a Glare node to this scene's compositing. "
                    "This affects everything in the scene",
        default=False,
    )
    render_engine: EnumProperty(
        name="Render Engine",
        items=ENGINES,
        default='CURRENT',
        description="Choose the render engine for the entire scene",
    )

    def _engine(self, context):
        if self.render_engine != 'CURRENT':
            return self.render_engine
        return RENDER_ENGINE if getattr(self, "use_render_engine", False) else context.scene.render.engine

    def draw_options(self, layout, context):
        layout.prop(self, "import_as")
        layout.prop(self, "render_engine")
        open_brush = self._engine(context) == RENDER_ENGINE
        draw_engine_error(layout, self.import_as, self._engine(context))
        if self.import_as != 'MESH' and not open_brush:
            note = layout.column(align=True)
            note.label(text="Flat strokes only.", icon='INFO')
            note.label(text="Use Mesh for real brushes.", icon='BLANK1')
        if self.import_as == 'MESH':
            layout.prop(self, "use_lights")
            layout.prop(self, "use_sky")
            layout.prop(self, "use_fog")
            if self._engine(context) == EEVEE:
                layout.prop(self, "additive_boost", slider=True)
            if self.render_engine == 'CYCLES':
                layout.prop(self, "transparent_bounces")
            layout.prop(self, "use_glow")
        elif open_brush:
            layout.prop(self, "use_lights", text="Ambient and Directional Lights")
            layout.prop(self, "use_sky")
        else:
            layout.prop(self, "use_stroke_lights")
            layout.prop(self, "use_stroke_sky")
            layout.prop(self, "use_fog")

        if self.import_as != "CURVE":
            layout.prop(self, "playback")
        layout.prop(self, "use_camera")
        layout.prop(self, "use_paths")
        layout.prop(self, "use_models")
        layout.prop(self, "use_images")
        layout.prop(self, "use_text")
        if self.use_models or self.use_images or self.use_text:
            layout.prop(self, "media_library")

    def import_steps(self, context, filepath):
        """Import while yielding progress from 0 to 1. Returns (report type, message) or raises ImportFailed."""
        engine = self._engine(context)
        error = engine_error(self.import_as, engine)
        if error:
            raise ImportFailed(error)
        shared = self.import_as == 'MESH' or engine == RENDER_ENGINE
        try:
            result = yield from import_tilt_steps(
                context, filepath, geometry=self.import_as,
                additive_boost=self.additive_boost if engine == EEVEE else None,
                open_brush=engine == RENDER_ENGINE,
                use_lights=self.use_lights if shared else self.use_stroke_lights,
                use_sky=self.use_sky if shared else self.use_stroke_sky,
                use_camera=self.use_camera, use_fog=self.use_fog and (self.import_as == 'MESH' or not shared),
                use_models=self.use_models, use_images=self.use_images,
                playback=self.playback, use_paths=self.use_paths, use_text=self.use_text,
                media_library=self.media_library)
        except MeshesUnavailable as e:
            raise ImportFailed(str(e)) from e
        except (BadTilt, zipfile.BadZipFile, OSError, KeyError, ValueError, struct.error) as e:
            raise ImportFailed(f"Couldn't read {filepath}: {e}") from e

        if context.mode == 'OBJECT':
            for ob in context.selected_objects:
                ob.select_set(False)
            result.object.select_set(True)
            context.view_layer.objects.active = result.object
        if engine != context.scene.render.engine:
            context.scene.render.engine = engine
        if self.import_as == 'MESH' and self.render_engine == 'CYCLES':
            context.scene.cycles.transparent_max_bounces = self.transparent_bounces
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
        return 'WARNING' if warn else 'INFO', message


@saved_settings.remember("open_brush_tilt")
class OpenBrushTiltSettings(TiltOptions, bpy.types.PropertyGroup):
    """Options for add-ons that import sketches into an existing scene, such as the Icosa Gallery add-on.

    They draw these with draw_options and import with import_steps. The defaults keep the scene's lighting.
    """
    import_as: EnumProperty(name="Import As", items=GEOMETRIES, default='MESH')
    render_engine: EnumProperty(
        name="Render Engine", items=ENGINES, default=EEVEE,
        description="Choose the render engine for the entire scene",
    )
    use_lights: BoolProperty(
        name="Import Lights", default=False,
        description="Import lights and ambient color from the sketch or its environment preset. "
                    "This affects the whole scene and leaves existing lights in place",
    )
    use_sky: BoolProperty(
        name="Import Sky", default=False, description="Use the sketch's background gradient as the scene World",
    )


class IMPORT_SCENE_OT_tilt(TiltOptions, bpy.types.Operator, ImportHelper):
    """Import the brush strokes from an Open Brush or Tilt Brush sketch"""
    bl_idname = "import_scene.tilt"
    bl_label = "Import Open Brush"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".tilt"
    filter_glob: StringProperty(default="*.tilt", options={'HIDDEN'})
    # Existing Python callers passed this flag before the engine menu was added.
    use_render_engine: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    # Set when the file browser opens, so that scripts neither use nor change the saved options
    remember: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def draw(self, context):
        self.draw_options(self.layout, context)

    def invoke(self, context, event):
        # Keep any options that were chosen earlier in this session or passed in
        names = [name for name in saved_settings.option_names(TiltOptions) if not self.properties.is_property_set(name)]
        saved_settings.restore(self.bl_idname, self.properties, names)
        self.remember = True
        return super().invoke(context, event)

    def execute(self, context):
        if self.remember:
            saved_settings.save(self.bl_idname, self.properties, saved_settings.option_names(TiltOptions))
        try:
            report, message = run_steps(self.import_steps(context, self.filepath), context)
        except ImportFailed as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.report({report}, message)
        return {'FINISHED'}


def _menu_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_tilt.bl_idname, text="Open Brush (.tilt)")


def register():
    bpy.utils.register_class(OpenBrushGltfSettings)
    bpy.types.WindowManager.open_brush_gltf = PointerProperty(type=OpenBrushGltfSettings)
    bpy.utils.register_class(OpenBrushTiltSettings)
    bpy.types.WindowManager.open_brush_tilt = PointerProperty(type=OpenBrushTiltSettings)
    saved_settings.register()
    bpy.utils.register_class(IMPORT_SCENE_OT_tilt)
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)
    live_painting.register()


def unregister():
    live_painting.unregister()
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_tilt)
    saved_settings.unregister()
    del bpy.types.WindowManager.open_brush_tilt
    bpy.utils.unregister_class(OpenBrushTiltSettings)
    del bpy.types.WindowManager.open_brush_gltf
    bpy.utils.unregister_class(OpenBrushGltfSettings)

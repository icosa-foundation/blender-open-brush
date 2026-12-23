"""Import Open Brush and Tilt Brush sketches (.tilt) as Grease Pencil."""

import struct
import zipfile

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .importer import import_tilt
from .shared.tilt import BadTilt

RENDER_ENGINE = 'OPENBRUSH'


def _has_render_engine() -> bool:
    """Whether the Open Brush Render Engine add-on is enabled."""
    return any(getattr(cls, 'bl_idname', None) == RENDER_ENGINE for cls in bpy.types.RenderEngine.__subclasses__())


class IMPORT_SCENE_OT_tilt(bpy.types.Operator, ImportHelper):
    """Import the brush strokes from an Open Brush or Tilt Brush sketch"""
    bl_idname = "import_scene.tilt"
    bl_label = "Import Open Brush"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".tilt"
    filter_glob: StringProperty(default="*.tilt", options={'HIDDEN'})
    use_render_engine: BoolProperty(
        name="Use Open Brush Render Engine",
        description="Set this scene to render with the Open Brush Render Engine add-on",
        default=False,
    )

    def draw(self, context):
        row = self.layout.row()
        row.enabled = _has_render_engine()
        row.prop(self, "use_render_engine")

    def execute(self, context):
        try:
            result = import_tilt(context, self.filepath)
        except (BadTilt, zipfile.BadZipFile, OSError, KeyError, ValueError, struct.error) as e:
            self.report({'ERROR'}, f"Couldn't read {self.filepath}: {e}")
            return {'CANCELLED'}

        if context.mode == 'OBJECT':
            for ob in context.selected_objects:
                ob.select_set(False)
            result.object.select_set(True)
            context.view_layer.objects.active = result.object
        if self.use_render_engine and _has_render_engine():
            context.scene.render.engine = RENDER_ENGINE

        if result.skipped_count:
            self.report({'WARNING'}, f"Imported {result.stroke_count} strokes, skipped {result.skipped_count} "
                                     "that were empty or damaged")
        else:
            self.report({'INFO'}, f"Imported {result.stroke_count} strokes")
        return {'FINISHED'}


def _menu_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_tilt.bl_idname, text="Open Brush (.tilt)")


def register():
    bpy.utils.register_class(IMPORT_SCENE_OT_tilt)
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_tilt)

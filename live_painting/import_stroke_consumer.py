"""Translate the Open Brush listener protocol into the importer's stroke records."""

import queue
import sys
import zlib

import bpy
import numpy as np
from mathutils import Euler

from .brush_sizes import BRUSH_SIZES, DEFAULT_BRUSH_SIZE
from .stroke_consumer import BaseStrokeConsumer
from .stroke_wire import Packet


def importer():
    # Extension repository names are configurable. Find the registered operator
    # instead of assuming bl_ext.user_default or importing a disabled add-on.
    operator = getattr(bpy.types, 'IMPORT_SCENE_OT_tilt', None)
    module = sys.modules.get(getattr(operator, '__module__', ''))
    if hasattr(getattr(module, 'pipeline', None), 'stream_strokes'):
        return module
    return None


def configuration_error(context):
    settings = context.scene.openbrush_settings
    engine = settings.render_engine
    if engine == 'CURRENT':
        engine = context.scene.render.engine
    api = importer()
    if api:
        return api.engine_error(settings.stroke_type, engine)
    if settings.stroke_type == 'MESH' or settings.render_engine != 'CURRENT':
        return "Enable or update the Open Brush Importer for Mesh and renderer selection"
    return ""


def stroke_dimensions(guid, slider, width):
    """Recover pointer size and canvas scale while preserving the transmitted width."""
    if not np.isfinite(slider) or (width is not None and (not np.isfinite(width) or width <= 0)):
        raise ValueError("Invalid brush size")
    low, high, _ = BRUSH_SIZES.get(guid, DEFAULT_BRUSH_SIZE)
    a, span = low ** .5, high ** .5 - low ** .5
    if width is None:
        return (a + span * max(slider, 0.)) ** 2, 1.
    if guid not in BRUSH_SIZES:
        return width, 1.
    # Painting reports the normalized size. Playback in PR 1262 multiplies
    # that value by scale, which we can detect when it exceeds one.
    if slider > 1 and span > 0:
        # For x = sqrt(scale), a*x² - sqrt(width)*x + span*slider = 0.
        # Prefer the larger pointer size if both roots are in range.
        discriminant = width - 4 * a * span * slider
        if discriminant >= 0:
            total = width ** .5 + discriminant ** .5
            for x in (2 * span * slider / total, total / (2 * a)):
                scale = x * x
                if scale >= slider * (1 - 1e-6):
                    return width / scale, scale
    size = (a + span * min(1., max(0., slider))) ** 2
    return size, width / size


def stroke_record(api, consumer):
    path = np.asarray(consumer.current_path, dtype=float)
    if path.ndim != 2 or path.shape[1] not in (3, 6, 7) or len(path) < 2 or not np.isfinite(path).all():
        raise ValueError("Expected at least two finite control points")
    guid = (consumer.current_brush or '').lower()
    size, scale = stroke_dimensions(guid, consumer.current_brush_size, consumer.current_brush_width)
    rgb = consumer.current_srgb
    if len(rgb) != 3 or not np.isfinite(rgb).all():
        raise ValueError("Invalid stroke colour")
    count = len(path)
    rotations = np.tile([0., 0., 0., 1.], (count, 1))
    if path.shape[1] >= 6:
        # Unity applies Z, X, Y. The file importer expects xyzw in Unity space.
        for i, angles in enumerate(np.deg2rad(path[:, 3:6])):
            q = Euler(tuple(angles), 'ZXY').to_quaternion()
            rotations[i] = (q.x, q.y, q.z, q.w)
    # No seed or clock is transmitted. Keep replay deterministic across modes.
    seed = zlib.crc32(path.astype('<f4').tobytes()) & 0x7fffffff
    return api.pipeline.SketchStroke(
        brush_guid=guid, positions=path[:, :3], orientations=rotations,
        pressures=path[:, 6] if path.shape[1] == 7 else np.ones(count),
        timestamps=np.arange(count, dtype=np.uint32) * 16,
        colors=np.tile(rgb, (count, 1)), color=(*rgb, 1.), size=size, scale=scale, seed=seed)


class ImportStrokeConsumer(BaseStrokeConsumer):
    def process_queue(self):
        if self.stroke_queue.empty():
            return
        api = importer()
        settings = bpy.context.scene.openbrush_settings
        batch = []
        # Bound work per timer tick when Open Brush replays a whole sketch.
        while len(batch) < 32:
            try:
                command = self.stroke_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(command, Packet):
                batch.append(command.stroke(api))
                continue
            self.decode_command(command)
            if self.path_ready:
                self.path_ready = False
                try:
                    batch.append(stroke_record(api, self))
                except (ValueError, TypeError, OverflowError) as exc:
                    settings.last_error = str(exc)
                    print("Open Brush skipped a stroke:", exc)
        if batch:
            _, empty, substitutes = api.pipeline.stream_strokes(
                bpy.context, batch, settings.stroke_type, settings.render_engine, settings.additive_boost)
            if empty or substitutes:
                settings.last_error = f"{empty} empty strokes, {substitutes} substitutes"
            for window in bpy.context.window_manager.windows:
                for area in window.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.tag_redraw()

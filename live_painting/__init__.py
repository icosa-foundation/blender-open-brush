bl_info = {
    "name": "HTTP Listener",
    "blender": (3, 4, 0),
    "category": "System",
}
import bpy
import threading
import json
import http.server
import zlib
import socketserver
import queue
import importlib
from urllib.parse import unquote_plus
from bpy.props import EnumProperty, StringProperty, IntProperty
from bpy.types import AddonPreferences, PropertyGroup

# Import the module with a distinct name to avoid conflict
from . import stroke_wire
from . import stroke_consumer as stroke_consumer_module
from . import grease_pencil_stroke_consumer as gp_consumer_module
from . import curve_stroke_consumer as curve_consumer_module
from . import brush_mappings as brush_mappings_module

if "bpy" in locals():
    importlib.reload(stroke_consumer_module)
    importlib.reload(brush_mappings_module)
    importlib.reload(gp_consumer_module)
    importlib.reload(curve_consumer_module)

from .import_stroke_consumer import ImportStrokeConsumer, importer, configuration_error
from .grease_pencil_stroke_consumer import GreasePencilStrokeConsumer
from .curve_stroke_consumer import CurveStrokeConsumer

DEFAULT_LISTENER_PORT = 8080
DEFAULT_OB_HOST = "localhost"
DEFAULT_OB_PORT = 40074

httpd = None
server_thread = None
active_listener_port = DEFAULT_LISTENER_PORT
log_incoming = False
polling_active = False
stroke_queue = queue.Queue()
STROKE_CONSUMER_INSTANCE = None  # Will be set based on preference

def get_stroke_consumer():
    """Get the appropriate stroke consumer based on user preference."""
    global STROKE_CONSUMER_INSTANCE
    
    kind = bpy.context.scene.openbrush_settings.stroke_type
    if importer():
        consumer = ImportStrokeConsumer
    elif kind == 'CURVE':
        consumer = CurveStrokeConsumer
    elif kind == 'GREASE_PENCIL':
        consumer = GreasePencilStrokeConsumer
    else:
        raise RuntimeError("Enable or update the Open Brush Importer for Mesh")
    if not isinstance(STROKE_CONSUMER_INSTANCE, consumer):
        STROKE_CONSUMER_INSTANCE = consumer(stroke_queue)
    return STROKE_CONSUMER_INSTANCE

def _update_log_incoming(self, context):
    global log_incoming
    log_incoming = self.log_incoming

def _generate_client_id():
    import random, string
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))


class OpenBrushAddonPreferences(AddonPreferences):
    bl_idname = __name__

    openbrush_host: StringProperty(
        name="Open Brush Host",
        description="Hostname or IP where Open Brush is running",
        default=DEFAULT_OB_HOST,
    )
    openbrush_port: IntProperty(
        name="Open Brush Port",
        description="Port that Open Brush listens on",
        default=DEFAULT_OB_PORT,
        min=1,
        max=65535,
    )
    listener_port: IntProperty(
        name="Listener Port",
        description="Local port this Blender plugin listens on for incoming strokes",
        default=DEFAULT_LISTENER_PORT,
        min=1,
        max=65535,
    )
    callback_host: StringProperty(
        name="Callback Host",
        description="IP or hostname Open Brush should call back on (use LAN IP if Open Brush runs on a different machine)",
        default="localhost",
    )
    connection_mode: EnumProperty(
        name="Connection Mode",
        description="How this plugin receives strokes from Open Brush",
        items=[
            ('HTTP_LISTENER', "HTTP Listener", "Open Brush pushes strokes to a local HTTP server"),
            ('POLL', "Poll", "Blender periodically polls Open Brush for new strokes"),
        ],
        default='HTTP_LISTENER',
    )
    stroke_format: EnumProperty(
        name="Stroke Format",
        items=[('AUTO', "Auto", "Prefer binary when both the sender and importer support it"),
               ('BINARY', "Binary", "Fixed OBS1 records with complete stroke metadata"),
               ('JSON', "JSON", "One self-contained stroke per POST"),
               ('TEXT', "Legacy Text", "Separate brush and path commands")],
        default='AUTO')
    compress_strokes: bpy.props.BoolProperty(
        name="Gzip", description="Compress stroke POSTs of 4 KiB or more", default=True)
    client_id: StringProperty(
        name="Client ID",
        description="Unique identifier sent to Open Brush when registering in Poll mode",
        default="",
    )
    poll_interval: bpy.props.FloatProperty(
        name="Poll Interval",
        description="How often (in seconds) to poll Open Brush for new strokes",
        default=0.5,
        min=0.05,
        max=30.0,
        soft_max=5.0,
    )
    log_incoming: bpy.props.BoolProperty(
        name="Log Incoming Messages",
        description="Print incoming HTTP request data to the Blender console",
        default=False,
        update=_update_log_incoming,
    )

    def draw(self, context):
        global httpd, polling_active
        layout = self.layout

        layout.prop(self, "connection_mode")

        layout.separator()

        col = layout.column(align=True)
        col.label(text="Open Brush:")
        col.prop(self, "openbrush_host", text="Host")
        col.prop(self, "openbrush_port", text="Port")

        layout.separator()

        if self.connection_mode == 'HTTP_LISTENER':
            col = layout.column(align=True)
            col.label(text="Blender Listener:")
            row = col.row(align=True)
            row.prop(self, "listener_port", text="Port")
            row.enabled = httpd is None
            col.prop(self, "stroke_format")
            if self.stroke_format != 'TEXT':
                col.prop(self, "compress_strokes")

            layout.separator()

            col = layout.column(align=True)
            col.label(text="Callback Host (reported to Open Brush):")
            row = col.row(align=True)
            row.prop(self, "callback_host", text="")
            row.operator("http_listener.detect_lan_ip", text="Detect LAN IP")

        else:  # POLL
            col = layout.column(align=True)
            col.label(text="Poll:")
            row = col.row(align=True)
            row.prop(self, "client_id", text="Client ID")
            row.operator("http_listener.generate_client_id", text="Generate")
            col.prop(self, "poll_interval", text="Interval (s)")

        layout.separator()

        layout.prop(self, "log_incoming")


class OpenBrushSettings(PropertyGroup):
    stroke_type: EnumProperty(
        name="Stroke Type",
        description="Choose how strokes are created in Blender",
        items=[
            ('GREASE_PENCIL', "Grease Pencil", "Create strokes as Grease Pencil objects"),
            ('CURVE', "Curves", "3D poly splines with editable radii"),
            ('MESH', "Mesh", "Brush geometry from the Open Brush Importer"),
        ],
        default='GREASE_PENCIL',
    )
    render_engine: EnumProperty(
        name="Render Engine", description="Applied to the whole scene when the next stroke arrives",
        items=[('CURRENT', "Keep Current", "Leave the render engine unchanged"),
               ('BLENDER_EEVEE', "EEVEE", "Blender real-time renderer"),
               ('CYCLES', "Cycles", "Blender path tracer"),
               ('OPENBRUSH', "Open Brush", "Brush shaders with wgpu")],
        default='CURRENT',
    )
    additive_boost: bpy.props.FloatProperty(
        name="Additive Boost", min=0, max=4, default=0,
        description="Initial boost for a new EEVEE mesh stream. Adjust it on the stream root afterwards")
    last_error: StringProperty(options={'SKIP_SAVE', 'HIDDEN'})


class RequestHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler for Blender OpenBrush connector."""

    def log_message(self, format, *args):
        """Override to gate default per-request stderr output behind the flag."""
        if log_incoming:
            print(f"[OpenBrush] {format % args}")

    def _log_raw(self, method, raw_body=None):
        if not log_incoming:
            return
        print(f"[OpenBrush] {method} {self.path}")
        print(f"[OpenBrush] Headers: {dict(self.headers)}")
        if raw_body is not None:
            print(f"[OpenBrush] Raw body ({len(raw_body)} bytes): {raw_body}")

    def do_POST(self):
        """Accept one JSON stroke, an OBS1 batch or the legacy form body."""
        try:
            length = int(self.headers.get('Content-Length', 0))
            if length <= 0 or length > stroke_wire.LIMIT:
                self.send_error(413 if length > stroke_wire.LIMIT else 400)
                return
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Truncated request")
            content_type = self.headers.get_content_type()
            if content_type in (stroke_wire.BINARY, stroke_wire.JSON):
                self._log_raw('POST')
                encoding = self.headers.get("Content-Encoding", "identity").strip().lower()
                # Parse and validate the entire batch before queuing any part of it.
                for packet in stroke_wire.decode(body, content_type, encoding):
                    stroke_queue.put(packet)
            else:
                self._log_raw('POST', body)
                stroke_queue.put(unquote_plus(body.decode('utf-8')))
        except (ValueError, TypeError, KeyError, OverflowError, OSError, EOFError,
                zlib.error, RecursionError) as exc:
            if log_incoming:
                print(f"[OpenBrush] Invalid stroke POST: {exc}")
            self.send_error(400, "Invalid stroke POST")
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"status":"queued"}')

    def do_GET(self):
        """Handles GET requests with URL parameters."""
        from urllib.parse import urlparse
        try:
            self._log_raw('GET')
            query_string = urlparse(self.path).query
            if query_string:
                stroke_queue.put(query_string)
            result = {'status': 'success'}
        except Exception as e:
            print(f"[OpenBrush] GET error: {e}")
            result = {'status': 'error', 'message': str(e)}

        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(result).encode('utf-8'))


def start_http_server(port=DEFAULT_LISTENER_PORT):
    global httpd, server_thread, active_listener_port

    if httpd is None:
        handler = RequestHandler
        httpd = socketserver.TCPServer(("", port), handler)
        active_listener_port = port
        server_thread = threading.Thread(target=httpd.serve_forever)
        server_thread.start()

def stop_http_server():
    global httpd, server_thread

    if httpd is not None:
        httpd.shutdown()
        httpd.server_close()
        server_thread.join()
        httpd = None
        server_thread = None

def _do_poll(ob_host, ob_port, client_id):
    """Runs in a background thread — fetches one poll batch from Open Brush."""
    import urllib.request, urllib.error
    try:
        url = f"http://{ob_host}:{ob_port}/api/v1?query.outgoing.poll={client_id}"
        if log_incoming:
            print(f"[OpenBrush] POLL request: {url}")
        response = urllib.request.urlopen(url, timeout=2)
        data = response.read().decode('utf-8')
        if log_incoming:
            print(f"[OpenBrush] POLL response: {data}")
        for line in data.splitlines():
            line = line.strip()
            if line:
                stroke_queue.put(line)
    except urllib.error.URLError:
        pass  # Open Brush not reachable; stay silent
    except Exception as e:
        print(f"[OpenBrush] Poll error: {e}")

def poll_open_brush():
    """Blender timer — spawns a thread to fetch strokes, returns next interval."""
    if not polling_active:
        return None  # returning None unregisters the timer
    addon = bpy.context.preferences.addons.get(__name__)
    if not addon:
        return None
    prefs = addon.preferences
    threading.Thread(
        target=_do_poll,
        args=(prefs.openbrush_host, prefs.openbrush_port, prefs.client_id),
        daemon=True,
    ).start()
    return prefs.poll_interval

def process_stroke_queue():
    if not stroke_queue.empty() and bpy.context.scene:
        settings = bpy.context.scene.openbrush_settings
        try:
            if not configuration_error(bpy.context):
                settings.last_error = ""
                get_stroke_consumer().process_queue()
        except Exception as exc:
            # An individual bad stroke must not unregister Blender's timer.
            import traceback
            traceback.print_exc()
            settings.last_error = str(exc)
    return 0.1  # seconds until next call

class HTTP_LISTENER_OT_toggle(bpy.types.Operator):
    bl_idname = "http_listener.toggle"
    bl_label = "Start"

    def execute(self, context):
        global httpd, polling_active
        prefs = context.preferences.addons[__name__].preferences

        if prefs.connection_mode == 'HTTP_LISTENER':
            if httpd is None:
                start_http_server(prefs.listener_port)
                self.report({'INFO'}, f"HTTP Listener started on port {prefs.listener_port}")
            else:
                stop_http_server()
                self.report({'INFO'}, "HTTP Listener stopped")
        else:  # POLL
            if not polling_active:
                if not prefs.client_id:
                    prefs.client_id = _generate_client_id()
                polling_active = True
                bpy.app.timers.register(poll_open_brush, first_interval=prefs.poll_interval)
                self.report({'INFO'}, f"Polling started (client ID: {prefs.client_id})")
            else:
                polling_active = False
                self.report({'INFO'}, "Polling stopped")

        return {'FINISHED'}

def registration_command(base_url, prefs, available):
    """Negotiate once per HTTP callback. The old API returns 'unknown query'."""
    import urllib.request
    import urllib.error
    fmt = prefs.stroke_format
    if not available:
        if fmt not in ('AUTO', 'TEXT'):
            raise ValueError("Enable or update Open Brush Importer for JSON or binary")
        fmt = 'TEXT'
    if fmt != 'TEXT':
        try:
            with urllib.request.urlopen(base_url + "?query.strokes.format", timeout=3) as response:
                supported = response.read(64).strip() == b'OBS1'
        except urllib.error.HTTPError as exc:
            if exc.code not in (400, 404):
                raise
            supported = False
        if fmt == 'AUTO':
            fmt = 'BINARY' if supported else 'TEXT'
        elif not supported:
            raise ValueError("This Open Brush build needs Legacy Text. Choose Auto or update Open Brush")
    callback = f"http://{prefs.callback_host}:{active_listener_port}/"
    if fmt == 'TEXT':
        return 'listenfor.strokes=' + callback, fmt
    gzip = str(prefs.compress_strokes).lower()
    return f"listenfor.strokes.{fmt.lower()}={callback},{gzip}", fmt


class HTTP_LISTENER_OT_register(bpy.types.Operator):
    bl_idname = "http_listener.register"
    bl_label = "Register with Open Brush"

    def execute(self, context):
        import urllib.request
        import urllib.error
        try:
            prefs = context.preferences.addons[__name__].preferences
            ob_host = prefs.openbrush_host
            ob_port = prefs.openbrush_port

            base_url = f"http://{ob_host}:{ob_port}/api/v1"
            if prefs.connection_mode == 'HTTP_LISTENER':
                command, fmt = registration_command(base_url, prefs, importer() is not None)
            else:
                if not prefs.client_id:
                    prefs.client_id = _generate_client_id()
                command, fmt = f"listenfor.strokes={prefs.client_id},true", 'TEXT'

            with urllib.request.urlopen(base_url + '?' + command, timeout=5) as response:
                self.report({'INFO'}, f"Registered with Open Brush ({fmt})")
            return {'FINISHED'}
        except urllib.error.URLError as e:
            if hasattr(e, 'reason'):
                self.report({'ERROR'}, f"Failed to connect to Open Brush: {e.reason}")
            elif hasattr(e, 'code'):
                self.report({'ERROR'}, f"Open Brush returned error code: {e.code}")
            else:
                self.report({'ERROR'}, f"Failed to register: {str(e)}")
        except Exception as e:
            self.report({'ERROR'}, f"Unexpected error: {str(e)}")
        
        return {'CANCELLED'}

class HTTP_LISTENER_OT_generate_client_id(bpy.types.Operator):
    bl_idname = "http_listener.generate_client_id"
    bl_label = "Generate Client ID"
    bl_description = "Generate a random short client ID for Poll mode"

    def execute(self, context):
        prefs = context.preferences.addons[__name__].preferences
        prefs.client_id = _generate_client_id()
        self.report({'INFO'}, f"Client ID set to {prefs.client_id}")
        return {'FINISHED'}


class HTTP_LISTENER_OT_detect_lan_ip(bpy.types.Operator):
    bl_idname = "http_listener.detect_lan_ip"
    bl_label = "Detect LAN IP"
    bl_description = "Auto-detect this machine's LAN IP address and use it as the callback host"

    def execute(self, context):
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            prefs = context.preferences.addons[__name__].preferences
            prefs.callback_host = ip
            self.report({'INFO'}, f"Callback host set to {ip}")
        except Exception as e:
            self.report({'ERROR'}, f"Could not detect LAN IP: {e}")
        return {'FINISHED'}


class HTTP_LISTENER_PT_panel(bpy.types.Panel):
    bl_label = "HTTP Listener"
    bl_idname = "HTTP_LISTENER_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Open Brush'

    def draw(self, context):
        global httpd, polling_active
        layout = self.layout
        settings = context.scene.openbrush_settings
        prefs = context.preferences.addons[__name__].preferences

        layout.prop(settings, "stroke_type", text="Geometry")
        layout.prop(settings, "render_engine")
        engine = context.scene.render.engine if settings.render_engine == 'CURRENT' else settings.render_engine
        if settings.stroke_type == 'MESH' and engine == 'BLENDER_EEVEE':
            layout.prop(settings, "additive_boost", slider=True)
        problem = configuration_error(context)
        error = problem or settings.last_error
        if error:
            layout.label(text=error, icon='ERROR')

        layout.separator()

        is_poll = prefs.connection_mode == 'POLL'
        is_active = polling_active if is_poll else httpd is not None

        if is_poll and prefs.client_id:
            layout.label(text=f"Client ID: {prefs.client_id}", icon='LINKED')

        row = layout.row()
        if is_active:
            label = "Stop Polling" if is_poll else "Stop Listener"
            row.operator("http_listener.toggle", text=label, depress=True)
        else:
            row.enabled = not problem
            label = "Start Polling" if is_poll else "Start Listener"
            row.operator("http_listener.toggle", text=label)

        row = layout.row()
        row.enabled = not problem
        row.operator("http_listener.register")


def register():
    global log_incoming
    bpy.utils.register_class(OpenBrushAddonPreferences)
    prefs = bpy.context.preferences.addons.get(__name__)
    if prefs:
        log_incoming = prefs.preferences.log_incoming
    bpy.utils.register_class(OpenBrushSettings)
    bpy.types.Scene.openbrush_settings = bpy.props.PointerProperty(type=OpenBrushSettings)

    bpy.utils.register_class(HTTP_LISTENER_OT_toggle)
    bpy.utils.register_class(HTTP_LISTENER_OT_register)
    bpy.utils.register_class(HTTP_LISTENER_OT_generate_client_id)
    bpy.utils.register_class(HTTP_LISTENER_OT_detect_lan_ip)
    bpy.utils.register_class(HTTP_LISTENER_PT_panel)
    bpy.app.timers.register(process_stroke_queue)

def unregister():
    bpy.utils.unregister_class(HTTP_LISTENER_OT_toggle)
    bpy.utils.unregister_class(HTTP_LISTENER_OT_register)
    bpy.utils.unregister_class(HTTP_LISTENER_OT_generate_client_id)
    bpy.utils.unregister_class(HTTP_LISTENER_OT_detect_lan_ip)
    bpy.utils.unregister_class(HTTP_LISTENER_PT_panel)

    del bpy.types.Scene.openbrush_settings
    bpy.utils.unregister_class(OpenBrushSettings)
    bpy.utils.unregister_class(OpenBrushAddonPreferences)

    global polling_active
    polling_active = False  # causes poll_open_brush timer to self-unregister
    stop_http_server()
    try:
        bpy.app.timers.unregister(process_stroke_queue)
    except Exception:
        pass

if __name__ == "__main__":
    register()
"""Stateless stroke POSTs. No Blender data access from the HTTP server thread."""

import gzip
import io
import json
import struct
import uuid
from dataclasses import dataclass
from urllib.request import Request, urlopen

import numpy as np

from .brush_mappings import BRUSH_MAPPINGS, get_render_engine_brush_name

BINARY = "application/vnd.openbrush.strokes"
JSON = "application/json"
LIMIT = 16 * 1024 * 1024
HEADER = struct.Struct("<4sI16s6fiI")
POINT = np.dtype([("position", "<f4", 3), ("orientation", "<f4", 4),
                  ("pressure", "<f4"), ("time", "<u4")])


def _name(text):
    return ''.join(c for c in text.casefold() if c.isalnum())


_NAMES = {}
for _guid, _mapping in BRUSH_MAPPINGS.items():
    for _alias in (_mapping.name, get_render_engine_brush_name(_guid)):
        if _alias:
            _NAMES.setdefault(_name(_alias), _guid)


def brush_guid(brush):
    if not isinstance(brush, str):
        raise ValueError("Expected brush name or GUID")
    try:
        return str(uuid.UUID(brush))
    except ValueError:
        guid = _NAMES.get(_name(brush))
        if not guid:
            raise ValueError("Unknown brush name")
        return guid


@dataclass
class Packet:
    brush: str
    color: tuple
    size: float
    scale: float
    seed: int
    points: np.ndarray

    def validate(self):
        if (len(self.color) != 4 or self.size <= 0 or self.scale <= 0 or
                not np.isfinite((*self.color, self.size * self.scale)).all() or
                not -(2**31) <= self.seed < 2**31):
            raise ValueError("Invalid stroke metadata")
        if len(self.points) < 2:
            raise ValueError("Expected at least two points")
        for key in ('position', 'orientation', 'pressure'):
            if not np.isfinite(self.points[key]).all():
                raise ValueError("Non-finite point")
        if (np.linalg.norm(self.points['orientation'], axis=1) < 1e-6).any():
            raise ValueError("Zero quaternion")

    def stroke(self, api):
        # Only the main thread accesses the enabled importer.
        p = self.points
        return api.pipeline.SketchStroke(
            brush_guid=self.brush, positions=p['position'].astype(float),
            orientations=p['orientation'].astype(float), pressures=p['pressure'].astype(float),
            timestamps=p['time'].copy(), colors=np.tile(self.color[:3], (len(p), 1)),
            color=self.color, size=self.size, scale=self.scale, seed=self.seed)


def _json_packet(obj):
    if not isinstance(obj, dict) or not isinstance(obj.get("points"), list):
        raise ValueError("Expected a stroke object")
    color = tuple(map(float, obj['color']))
    if len(color) == 3:
        color += (1.,)
    points = np.empty(len(obj['points']), dtype=POINT)
    for i, row in enumerate(obj['points']):
        if not isinstance(row, list) or len(row) not in (3, 4, 7, 8, 9):
            raise ValueError("Invalid point layout")
        q = row[3:7] if len(row) >= 7 else (0., 0., 0., 1.)
        pressure = row[3] if len(row) == 4 else row[7] if len(row) >= 8 else 1.
        time = row[8] if len(row) == 9 else i * 16
        if not isinstance(time, int) or not 0 <= time <= 0xffffffff:
            raise ValueError("Expected unsigned millisecond timestamp")
        points[i] = (row[:3], q, pressure, time)
    return Packet(brush_guid(obj['brush']), color, float(obj['size']),
                  float(obj.get('scale', 1)), int(obj.get('seed', 0)), points)


def decode(data, content_type, encoding='identity'):
    if len(data) > LIMIT:
        raise ValueError("Stroke body too large")
    if encoding == 'gzip':
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = stream.read(LIMIT + 1)
    elif encoding != 'identity':
        raise ValueError("Unsupported content encoding")
    if not data or len(data) > LIMIT:
        raise ValueError("Invalid stroke body size")
    if content_type == JSON:
        records = [_json_packet(json.loads(data))]
    elif content_type == BINARY:
        offset = 0
        records = []
        while offset < len(data):
            if len(records) >= 4096 or len(data) - offset < HEADER.size:
                raise ValueError("Invalid OBS1 batch")
            magic, _, guid, r, g, b, a, size, scale, seed, count = HEADER.unpack_from(data, offset)
            offset += HEADER.size
            if magic != b'OBS1' or count < 2 or count * POINT.itemsize > len(data) - offset:
                raise ValueError("Invalid OBS1 record")
            points = np.frombuffer(data, POINT, count, offset)
            offset += count * POINT.itemsize
            records.append(Packet(str(uuid.UUID(bytes_le=guid)), (r, g, b, a), size, scale, seed, points))
    else:
        raise ValueError("Unsupported stroke type")
    for record in records:
        record.validate()
    return records


def encode(stroke, binary=False, sequence=0):
    """Serialize one importer SketchStroke in its own coordinate space."""
    if stroke.has_point_colors:
        raise ValueError("The stroke protocol supports a single colour per stroke")
    if not binary:
        rows = [list(map(float, (*p, *q, pressure))) + [int(time)]
                for p, q, pressure, time in zip(stroke.positions, stroke.orientations,
                                                stroke.pressures, stroke.timestamps, strict=True)]
        return json.dumps(dict(brush=stroke.brush_guid, color=stroke.color, size=stroke.size,
                               scale=stroke.scale, seed=int(stroke.seed), sequence=sequence, points=rows),
                          allow_nan=False, separators=(',', ':')).encode()
    points = np.empty(len(stroke.positions), dtype=POINT)
    points['position'], points['orientation'] = stroke.positions, stroke.orientations
    points['pressure'], points['time'] = stroke.pressures, stroke.timestamps
    return HEADER.pack(b'OBS1', sequence, uuid.UUID(stroke.brush_guid).bytes_le,
                       *stroke.color, stroke.size, stroke.scale, stroke.seed, len(points)) + points.tobytes()


def post_stroke(url, stroke, *, binary=False, compress=False, sequence=0):
    """POST one SketchStroke to an explicit URL. Call off the UI thread for long transfers."""
    body = encode(stroke, binary, sequence)
    headers = {'Content-Type': BINARY if binary else JSON}
    if compress:
        headers['Content-Encoding'] = 'gzip'
        body = gzip.compress(body, compresslevel=1)
    with urlopen(Request(url, data=body, headers=headers), timeout=10) as response:
        return response.status

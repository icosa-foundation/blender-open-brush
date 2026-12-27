"""Run with Python 3, then register the JSON callback shown below. No Blender needed."""

import gzip
import io
import json
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer

LIMIT = 16 * 1024 * 1024


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        encoding = self.headers.get("Content-Encoding", "identity").lower()
        if self.headers.get_content_type() != "application/json" or encoding not in ("identity", "gzip"):
            self.send_error(415, "Expected JSON, optionally gzipped")
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= LIMIT:
                self.send_error(413)
                return
            body = self.rfile.read(length)
            if encoding == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                    body = stream.read(LIMIT + 1)
                if len(body) > LIMIT:
                    self.send_error(413)
                    return
            stroke = json.loads(body)
            points = stroke["points"]
            if not isinstance(points, list) or len(points) < 2:
                raise ValueError("Expected two or more points")
            print(stroke["brush"], len(points), "points", flush=True)
        except (KeyError, TypeError, ValueError, OSError, EOFError, zlib.error):
            self.send_error(400, "Invalid stroke")
            return
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 8081), Receiver) as server:
        print("Register in a second terminal while Open Brush is running")
        print("curl 'http://127.0.0.1:40074/api/v1?listenfor.strokes.json=http://127.0.0.1:8081/'")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

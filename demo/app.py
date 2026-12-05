"""A demo checkout service that degrades under load, so the guard has something to catch.

    python demo/app.py           # listens on http://localhost:8080

Latency grows with the number of requests in flight; past CAPACITY it starts
returning 503s, like a service whose connection pool is exhausted.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CAPACITY = 40
BASE_MS = 20
_in_flight = 0
_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _serve(self):
        global _in_flight
        with _lock:
            _in_flight += 1
            load = _in_flight
        try:
            if self.path == "/health":
                return self._send(200, {"status": "ok", "in_flight": load})
            if load > CAPACITY:
                return self._send(503, {"error": "pool exhausted", "in_flight": load})
            time.sleep((BASE_MS + BASE_MS * (load / 10) ** 2) / 1000)
            synthetic = self.headers.get("X-Synthetic-Test") == "true"
            return self._send(200, {"ok": True, "synthetic": synthetic})
        finally:
            with _lock:
                _in_flight -= 1

    do_GET = do_POST = _serve

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def make_server(port: int = 8080, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    print("demo checkout service on http://localhost:8080")
    make_server().serve_forever()

"""HTTP front end on the standard library: one thread per connection, HTTP/1.1 keep-alive."""
from __future__ import annotations

import json
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .service import Raw, error

MAX_BODY = 64 * 1024 * 1024


def _header_text(value):
    """A header value as the client wrote it: http.server decodes headers as Latin-1, while
    clients send non-ASCII tokens and keys as UTF-8."""
    if value is None:
        return None
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


class Handler(BaseHTTPRequestHandler):
    """Hands each request to the service and writes its answer as JSON."""
    protocol_version = "HTTP/1.1"
    server_version = "exposure"
    sys_version = ""
    service = None          # set by `serve`

    def do_GET(self):  # pylint: disable=invalid-name
        """GET."""
        self._handle("GET")

    def do_POST(self):  # pylint: disable=invalid-name
        """POST."""
        self._handle("POST")

    def do_PUT(self):  # pylint: disable=invalid-name
        """PUT: not used by the API."""
        self._handle("PUT")

    def do_DELETE(self):  # pylint: disable=invalid-name
        """DELETE: not used by the API."""
        self._handle("DELETE")

    def do_PATCH(self):  # pylint: disable=invalid-name
        """PATCH: not used by the API."""
        self._handle("PATCH")

    def _body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            parts = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline().strip():
                        pass
                    return b"".join(parts)
                parts.append(self.rfile.read(size))
                self.rfile.readline()
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY:
            raise ValueError("body too large")
        return self.rfile.read(length) if length else b""

    def _handle(self, method):
        try:
            raw = self._body()
        except ValueError:
            # A bad or oversized Content-Length or a broken chunked body is a malformed body
            # (decision D15): the service still checks token and permission first, then
            # answers 422. The unread rest of the stream cannot be trusted, so close after.
            self.close_connection = True
            raw = None
        try:
            parts = urlsplit(self.path)
            keys = [_header_text(k) for k in self.headers.get_all("Idempotency-Key") or []]
            status, answer = self.service.handle(
                method, parts.path, parts.query, _header_text(self.headers.get("Authorization")),
                keys, raw)
        except Exception as failure:  # pylint: disable=broad-exception-caught
            sys.stderr.write(f"error: {method} {self.path}: {failure!r}\n")
            status, answer = error(500, "internal", "internal error")
        self._send(status, answer)

    def _send(self, status, answer):
        if answer is None:
            data = b""
        elif isinstance(answer, Raw):
            data = answer.data
        else:
            data = json.dumps(answer, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        if answer is not None:
            content_type = answer.content_type if isinstance(answer, Raw) else "application/json"
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        # The status line, headers and body leave in one write (D40): a separate small body
        # write after the headers waits for the client's delayed ACK under Nagle.
        self._headers_buffer.append(b"\r\n")
        self._headers_buffer.append(data)
        self.flush_headers()

    def log_message(self, format, *args):  # pylint: disable=redefined-builtin
        """Quiet: no per-request logging."""


class Server(ThreadingHTTPServer):
    """A threading server with a backlog wide enough for 50 requests in flight."""
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256

    def get_request(self):
        """Every accepted connection sends at once (TCP_NODELAY, D40), so a keep-alive client
        never waits ~40 ms for Nagle and delayed ACKs on a response."""
        conn, address = super().get_request()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return conn, address


def serve(service, port, host="0.0.0.0"):
    """Serve forever."""
    handler = type("BoundHandler", (Handler,), {"service": service})
    server = Server((host, port), handler)
    server.serve_forever()


def make_server(service, port, host="127.0.0.1"):
    """A server not yet serving (for tests)."""
    handler = type("BoundHandler", (Handler,), {"service": service})
    return Server((host, port), handler)

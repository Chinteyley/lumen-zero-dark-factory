"""The service over real HTTP in a child process: concurrency (L025, L177) and a kill with no
chance to shut down (L029, L176)."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import FEED, OPS, SCANNER, fleet_body  # noqa: E402  pylint: disable=wrong-import-position

STAGE = Path(__file__).resolve().parents[1]


def free_port():
    """A port nobody listens on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Process:
    """`python -m app` on a data directory."""

    def __init__(self, data_dir):
        self.data_dir, self.port, self.child = data_dir, free_port(), None

    def start(self):
        """Start and wait for /health."""
        env = {**os.environ, "PORT": str(self.port), "DATA_DIR": str(self.data_dir)}
        self.child = subprocess.Popen([sys.executable, "-m", "app"], cwd=STAGE, env=env)  # pylint: disable=consider-using-with
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if self.call("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        raise AssertionError("no /health")

    def kill(self):
        """SIGKILL: no chance to shut down."""
        self.child.send_signal(signal.SIGKILL)
        self.child.wait()

    def call(self, method, path, token=None, body=None, key=None):
        """(status, answer)."""
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=None if body is None else json.dumps(body).encode())
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        if key:
            request.add_header("Idempotency-Key", key)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                data = response.read()
                return response.status, json.loads(data) if data else None
        except urllib.error.HTTPError as failure:
            return failure.code, json.loads(failure.read())


@pytest.fixture
def proc(tmp_path):
    """A running service, reset to the small fleet."""
    process = Process(tmp_path / "data")
    process.start()
    assert process.call("POST", "/_test/reset", body=fleet_body())[0] == 204
    yield process
    if process.child.poll() is None:
        process.kill()


def test_concurrent_duplicates_take_effect_once(proc):  # L025 L177
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    with ThreadPoolExecutor(50) as pool:
        answers = list(pool.map(lambda _: proc.call("POST", "/releases", FEED, body, "same"),
                                range(50)))
    assert answers == [(201, {"release": {"ecosystem": "plain", **body, "requires": []}})] * 50


def test_fifty_in_flight(proc):  # L025
    def release(i):
        return proc.call("POST", "/releases", FEED,
                         {"package": "libz", "version": f"1.0.{i}", "day": 0}, f"k{i}")[0]
    with ThreadPoolExecutor(50) as pool:
        assert set(pool.map(release, range(200))) == {201}
    with ThreadPoolExecutor(50) as pool:
        statuses = pool.map(lambda _: proc.call("GET", "/summary", OPS)[0], range(100))
        assert set(statuses) == {200}


def raw_request(port, head):
    """Send raw request bytes and return the status code and JSON body of the answer."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(head)
        data = b""
        while b"\r\n\r\n" not in data:
            data += sock.recv(65536)
        header, _, rest = data.partition(b"\r\n\r\n")
        length = int(next(line.split(b":")[1] for line in header.split(b"\r\n")
                          if line.lower().startswith(b"content-length")))
        while len(rest) < length:
            rest += sock.recv(65536)
        return int(header.split(b" ")[1]), json.loads(rest[:length])


@pytest.mark.parametrize("length", [b"abc", b"-5", str(65 * 1024 * 1024).encode()])
def test_unreadable_bodies_are_422_after_token_checks(proc, length):  # D15 L052 L055
    def ask(path, token):
        return raw_request(proc.port, b"POST " + path + b" HTTP/1.1\r\nHost: x\r\n"
                           b"Authorization: Bearer " + token + b"\r\n"
                           b"Idempotency-Key: k\r\nContent-Length: " + length + b"\r\n\r\n")
    assert ask(b"/releases", b"nobody")[0] == 401
    assert ask(b"/releases", OPS.encode())[0] == 403
    status, answer = ask(b"/releases", FEED.encode())
    assert (status, answer["error"]["code"]) == (422, "validation_failed")
    assert ask(b"/_test/reset", b"")[0] == 422
    assert proc.call("GET", "/summary", OPS)[1]["day"] == 0     # still serving, unchanged


def test_kill_keeps_every_answer(proc):  # L029 L176
    assert proc.call("POST", "/releases", FEED,
                     {"package": "libz", "version": "1.0.0", "day": 0}, "r")[0] == 201
    proc.call("POST", "/advisories", FEED,
              {"advisory_id": "A1", "package": "libz",
               "ranges": [{"introduced": None, "fixed": None}], "severity": 50,
               "likelihood": 1, "day": 1}, "a")
    proc.call("POST", "/deployments/d1/scans", SCANNER,
              {"day": 2, "packages": [{"package": "libz", "version": "1.0.0"}]}, "s")
    plan = proc.call("POST", "/plans", OPS, {"day": 2, "slots": 3}, "p")
    summary = proc.call("GET", "/summary", OPS)
    proc.kill()
    proc.start()
    assert proc.call("GET", "/summary", OPS) == summary
    assert proc.call("POST", "/plans", OPS, {"day": 2, "slots": 3}, "p") == plan
    assert proc.call("POST", "/releases", FEED,
                     {"package": "libz", "version": "1.0.0", "day": 0}, "r")[0] == 201
    assert proc.call("POST", "/releases", FEED,
                     {"package": "libz", "version": "1.0.0", "day": 2}, "r2")[0] == 409


def test_public_dashboard(proc):  # L290 D26
    with urllib.request.urlopen(f"http://127.0.0.1:{proc.port}/dashboard", timeout=1) as page:
        assert page.status == 200
        assert page.headers["Content-Type"] == "text/html; charset=utf-8"
        assert page.read() == (STAGE / "app" / "dashboard.html").read_bytes()
    assert proc.call("POST", "/dashboard")[0] == 405


def test_yank_and_freeze_survive_kill(proc):
    release = {"ecosystem": "crane", "package": "x", "version": "1", "day": 0}
    yank = {**release, "version": "01-0"}
    freeze = {"deployment_id": "d1", "from": 0, "until": 3, "day": 0}
    assert proc.call("POST", "/releases", FEED, release, "r")[0] == 201
    for _ in range(2):
        assert proc.call("POST", "/yanks", FEED, yank, "y") == (200, {"yank": release})
        assert proc.call("POST", "/freezes", "team-t1", freeze, "f") == (201, {"freeze": freeze})
        proc.kill()
        proc.start()
    status, reply = proc.call("POST", "/yanks", FEED, release, "y2")
    assert (status, reply["error"]["code"]) == (409, "already_yanked")


# --- D40: no Nagle delay on keep-alive connections -----------------------------------------

def test_hundred_keep_alive_gets_over_one_connection_are_fast(proc):  # D40 L027
    """Each response used to wait ~40 ms for the client's delayed ACK (Nagle) in a container;
    100 requests over one kept-alive connection must finish well under 1 s."""
    import http.client  # pylint: disable=import-outside-toplevel
    connection = http.client.HTTPConnection("127.0.0.1", proc.port, timeout=5)
    try:
        for path, headers in (("/health", {}), ("/summary", {"Authorization": f"Bearer {OPS}"})):
            started = time.monotonic()
            for _ in range(100):
                connection.request("GET", path, headers=headers)
                response = connection.getresponse()
                assert response.status == 200 and response.read()
            took = time.monotonic() - started
            assert took < 0.5, f"100 keep-alive GET {path} took {took:.3f} s"
    finally:
        connection.close()


def test_accepted_connections_set_tcp_nodelay():  # D40
    from app.server import make_server  # pylint: disable=import-outside-toplevel
    server = make_server(None, 0)
    try:
        with socket.create_connection(server.server_address, timeout=5):
            conn, _ = server.get_request()
            try:
                assert conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0
            finally:
                conn.close()
    finally:
        server.server_close()


class _Writes:  # pylint: disable=too-few-public-methods
    """A wfile that records each write."""

    def __init__(self):
        self.writes = []

    def write(self, data):
        """Record one write."""
        self.writes.append(bytes(data))


@pytest.mark.parametrize("answer", [{"status": "ok"}, None])
def test_status_headers_and_body_leave_in_one_write(answer):  # D40
    from app.server import Handler  # pylint: disable=import-outside-toplevel
    handler = Handler.__new__(Handler)
    handler.request_version, handler.requestline, handler.command = "HTTP/1.1", "GET / HTTP/1.1", "GET"
    handler.client_address, handler.close_connection = ("127.0.0.1", 0), False
    handler.wfile = _Writes()
    handler._send(200, answer)  # pylint: disable=protected-access
    write, = handler.wfile.writes
    head, _, body = write.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200 ")
    assert body == (b'{"status":"ok"}' if answer else b"")
    assert f"Content-Length: {len(body)}".encode() in head

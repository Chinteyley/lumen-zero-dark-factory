"""Decisions D12–D15 (logged on main @ 73c0f5f after the first suite)."""
from __future__ import annotations

import json
import socket
from urllib.parse import urlsplit

import pytest

import helpers as h
from helpers import err, ok


def raw_http(request: bytes, timeout=3.0) -> tuple[int, dict]:
    u = urlsplit(h.BASE_URL)
    with socket.create_connection((u.hostname, u.port), timeout=timeout) as s:
        s.sendall(request)
        s.shutdown(socket.SHUT_WR)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1])
        length = 0
        for line in head.split(b"\r\n")[1:]:
            k, _, v = line.partition(b":")
            if k.strip().lower() == b"content-length":
                length = int(v.strip())
        while len(rest) < length:
            chunk = s.recv(65536)
            if not chunk:
                break
            rest += chunk
        return status, (json.loads(rest[:length]) if length else {})


def request(path, headers: dict, body: bytes = b"", method="POST") -> bytes:
    u = urlsplit(h.BASE_URL)
    lines = [f"{method} {path} HTTP/1.1", f"Host: {u.hostname}:{u.port}", "Connection: close"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


# D13 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("GET", "/releases"), ("GET", "/plans"), ("GET", "/tokens"), ("GET", "/advisories"),
    ("PUT", "/deployments/d1"), ("DELETE", "/deployments/d1"), ("POST", "/summary"),
    ("POST", "/exposures"), ("GET", "/deployments/d1/scans"), ("PATCH", "/advisories/A1"),
])
def test_wrong_method_is_405(w, method, path):                        # D13
    ok(w.advise("A1"), 201)
    r = w.ops.http.request(method, path, headers={"Authorization": f"Bearer {h.OPS}",
                                                  "Idempotency-Key": h.new_key()},
                           json={"day": 0})
    err(r, 405, "method_not_allowed")


@pytest.mark.parametrize("path", ["/nope", "/deployments", "/deployments/d1/extra",
                                  "/advisories/A1/exploited/x", "/_test/nope", "/"])
def test_unknown_path_is_404(w, path):                                # D13
    err(w.ops.get(path), 404, "not_found")


# D14 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("limit", ["+5", " 5", "5 ", "5.0", "1e2", "٥", "0x10", "-0"])
def test_limit_plain_digits_only(w, limit):                           # D14
    err(w.ops.get("/exposures", params={"limit": limit}), 422, "validation_failed")


def test_limit_leading_zero_digits_ok(w):                             # D14
    ok(w.ops.get("/exposures", params={"limit": "05"}))


# D12 -----------------------------------------------------------------------------------

def test_exposures_unknown_deployment_before_bad_limit(w):            # D12
    err(w.ops.get("/exposures", params={"deployment_id": "nope", "limit": "0"}), 404,
        "not_found")
    err(w.ops.get("/exposures", params={"deployment_id": "nope", "after": "x"}), 404,
        "not_found")


# D15 -----------------------------------------------------------------------------------

def test_invalid_utf8_body_is_422(w):                                 # D15
    r = w.feed.post("/releases", content=b'{"package": "li\xffz", "version": "1.0.0", '
                                         b'"day": 0}')
    err(r, 422, "validation_failed")


def test_bad_content_length_is_422():                                 # D15
    h.reset(h.STANDARD)
    status, body = raw_http(request("/releases", {
        "Authorization": f"Bearer {h.FEED}", "Idempotency-Key": h.new_key(),
        "Content-Type": "application/json", "Content-Length": "abc"}, b"{}"))
    assert status == 422 and body["error"]["code"] == "validation_failed", (status, body)


def test_oversized_content_length_is_422():                           # D15
    h.reset(h.STANDARD)
    status, body = raw_http(request("/releases", {
        "Authorization": f"Bearer {h.FEED}", "Idempotency-Key": h.new_key(),
        "Content-Type": "application/json", "Content-Length": "70000000"}, b"{}"))
    assert status == 422 and body["error"]["code"] == "validation_failed", (status, body)


def test_bad_content_length_still_401_without_token():                # D15 + L055
    h.reset(h.STANDARD)
    status, body = raw_http(request("/releases", {
        "Idempotency-Key": h.new_key(), "Content-Type": "application/json",
        "Content-Length": "abc"}, b"{}"))
    assert status == 401 and body["error"]["code"] == "unauthenticated", (status, body)

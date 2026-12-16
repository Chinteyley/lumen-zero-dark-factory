"""Shared helpers for the Stage 4 acceptance suite (black-box, plain HTTP).

Written from stage-4/LEDGER.md and stage-4/DECISIONS.md only. The service is reached at
BASE_URL (default http://127.0.0.1:8080).
"""
from __future__ import annotations

import functools
import json as jsonlib
import os
import re
import subprocess
import time
import uuid

import httpx

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
TIMEOUT = float(os.environ.get("ACCEPT_TIMEOUT", "1.0"))      # L027: 1 s per request
LONG_TIMEOUT = 10.0                                            # L027: reset / import
RESTART_CMD = os.environ.get("RESTART_CMD", "")                # e.g. docker restart --signal KILL <c>

FEED, SCANNER, OPS = "feed-tok", "scanner-tok", "ops-tok"
T1, T2 = "t1-tok", "t2-tok"

# d1: t1, crit 3, windows Sun-only (d mod 7 == 0)
# d2: t2, crit 5, windows 0 and 3
# d3: t1, crit 1, every day
# d10: t2, crit 2, windows 1  (sorts before d2 as a string)
STANDARD = {
    "teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 5, "windows": [3, 0]},
        {"deployment_id": "d3", "team_id": "t1", "criticality": 1,
         "windows": [0, 1, 2, 3, 4, 5, 6]},
        {"deployment_id": "d10", "team_id": "t2", "criticality": 2, "windows": [1]},
    ],
    "feed_token": FEED, "scanner_token": SCANNER, "ops_token": OPS,
}


def new_key() -> str:
    return uuid.uuid4().hex


def describe(resp: httpx.Response) -> str:
    return f"{resp.request.method} {resp.request.url} -> {resp.status_code} {resp.text[:400]}"


def ok(resp: httpx.Response, status: int = 200) -> dict:
    assert resp.status_code == status, f"expected {status}: {describe(resp)}"
    if status == 204:
        return {}
    return resp.json()


def err(resp: httpx.Response, status: int, code: str) -> dict:
    assert resp.status_code == status, f"expected {status} {code}: {describe(resp)}"
    body = resp.json()
    assert isinstance(body, dict) and set(body) == {"error"}, f"error shape: {describe(resp)}"
    assert body["error"].get("code") == code, f"expected code {code}: {describe(resp)}"
    assert isinstance(body["error"].get("message"), str), f"message missing: {describe(resp)}"
    return body


class Api:
    """One caller. `post` sends a fresh Idempotency-Key unless `key` is given; key=None in
    `raw_post` means no header at all."""

    def __init__(self, token: str | None = None, base_url: str = BASE_URL):
        self.token = token
        self.http = httpx.Client(base_url=base_url, timeout=TIMEOUT)

    def close(self):
        self.http.close()

    def _headers(self, token, key, extra):
        headers = {}
        tok = self.token if token is ... else token
        if tok is not None:
            headers["Authorization"] = f"Bearer {tok}"
        if key is not None:
            headers["Idempotency-Key"] = key
        headers.update(extra or {})
        return headers

    def get(self, path, params=None, token=..., headers=None, timeout=None):
        return self.http.get(path, params=params, headers=self._headers(token, None, headers),
                             timeout=timeout or TIMEOUT)

    def post(self, path, body=None, key=..., token=..., content=None, headers=None,
             timeout=None):
        if key is ...:
            key = new_key()
        h = self._headers(token, key, headers)
        if content is not None:
            h.setdefault("Content-Type", "application/json")
            return self.http.post(path, content=content, headers=h, timeout=timeout or TIMEOUT)
        return self.http.post(path, json=body, headers=h, timeout=timeout or TIMEOUT)


def reset(body: dict, http: httpx.Client | None = None) -> httpx.Response:
    client = http or httpx.Client(base_url=BASE_URL)
    try:
        return client.post("/_test/reset", json=body, timeout=LONG_TIMEOUT)
    finally:
        if http is None:
            client.close()


class World:
    """The standard fleet with one client per caller and terse action helpers."""

    def __init__(self, body: dict | None = None, base_url: str = BASE_URL):
        self.body = body or STANDARD
        self.base_url = base_url
        with httpx.Client(base_url=base_url) as http:
            r = reset(self.body, http)
        assert r.status_code == 204, f"reset: {describe(r)}"
        self.feed, self.scanner, self.ops = (Api(FEED, base_url), Api(SCANNER, base_url),
                                             Api(OPS, base_url))
        self.t1, self.t2 = Api(T1, base_url), Api(T2, base_url)
        self.anon = Api(None, base_url)
        self._all = [self.feed, self.scanner, self.ops, self.t1, self.t2, self.anon]

    def client(self, token):
        c = Api(token, self.base_url)
        self._all.append(c)
        return c

    def close(self):
        for c in self._all:
            c.close()

    # actions -----------------------------------------------------------------
    def release(self, package, version, day=0, eco=None, requires=None, **kw):
        body = {"package": package, "version": version, "day": day}
        if eco is not None:
            body["ecosystem"] = eco
        if requires is not None:
            body["requires"] = requires
        return self.feed.post("/releases", body, **kw)

    def advise(self, advisory_id, package="libz", ranges=None, severity=50, day=0,
               likelihood=100, eco=None, **kw):
        if ranges is None:
            ranges = [{"introduced": "1.0.0", "fixed": "2.0.0"}]
        body = {"advisory_id": advisory_id, "package": package, "ranges": ranges,
                "severity": severity, "likelihood": likelihood, "day": day}
        if eco is not None:
            body["ecosystem"] = eco
        return self.feed.post("/advisories", body, **kw)

    def yank(self, package, version, day=0, eco=None, **kw):
        body = {"package": package, "version": version, "day": day}
        if eco is not None:
            body["ecosystem"] = eco
        return self.feed.post("/yanks", body, **kw)

    def freeze(self, deployment_id, frm, until, day=0, caller=None, **kw):
        return (caller or self.ops).post("/freezes", {
            "deployment_id": deployment_id, "from": frm, "until": until, "day": day}, **kw)

    def flag(self, advisory_id, day=0, since=..., **kw):
        body = {"day": day}
        if since is not ...:
            body["since"] = since
        return self.feed.post(f"/advisories/{advisory_id}/exploited", body, **kw)

    # stage 4 ---------------------------------------------------------------------------
    def amend(self, advisory_id, day=0, ranges=..., severity=..., caller=None, **kw):
        body = {"day": day}
        if ranges is not ...:
            body["ranges"] = ranges
        if severity is not ...:
            body["severity"] = severity
        return (caller or self.feed).post(f"/advisories/{advisory_id}/amendments", body, **kw)

    def withdraw(self, advisory_id, day=0, caller=None, **kw):
        return (caller or self.feed).post(f"/advisories/{advisory_id}/withdrawal",
                                          {"day": day}, **kw)

    def accept(self, deployment_id, advisory_id, until, day=0, caller=None, **kw):
        return (caller or self.ops).post("/acceptances", {
            "deployment_id": deployment_id, "advisory_id": advisory_id, "until": until,
            "day": day}, **kw)

    def scan(self, deployment_id, day=0, running=None, **kw):
        running = running or {}
        packages = [pkg_entry(p, v) for p, v in running.items()]
        return self.scanner.post(f"/deployments/{deployment_id}/scans",
                                 {"day": day, "packages": packages}, **kw)

    def change(self, deployment_id, day=0, **fields):
        return self.ops.post(f"/deployments/{deployment_id}/changes", {"day": day, **fields})

    def plan(self, day, slots, **kw):
        return self.ops.post("/plans", {"day": day, "slots": slots}, **kw)

    def deployment(self, deployment_id, caller=None, as_of=None):
        params = None if as_of is None else {"as_of": as_of}
        return ok((caller or self.ops).get(f"/deployments/{deployment_id}",
                                           params=params))["deployment"]

    def summary(self, as_of=None, known=None):
        params = {}
        if as_of is not None:
            params["as_of"] = as_of
        if known is not None:
            params["known"] = known
        return ok(self.ops.get("/summary", params=params or None))

    def exposures(self, caller=None, **params):
        """Every open exposure visible to `caller`, following `after` pages."""
        caller = caller or self.ops
        out, after = [], None
        for _ in range(10000):
            q = dict(params)
            q.setdefault("limit", 500)
            if after:
                q["after"] = after
            page = ok(caller.get("/exposures", params=q))
            out.extend(page["exposures"])
            if not page["has_more"]:
                return out
            assert page["exposures"], "has_more true with an empty page"
            last = page["exposures"][-1]
            after = f"{last['deployment_id']}/{last['advisory_id']}"
        raise AssertionError("paging did not terminate")

    def ok_release(self, package, *versions, day=0, eco=None):
        for v in versions:
            ok(self.release(package, v, day, eco=eco), 201)


def req(package, introduced=None, fixed=None):
    """One requirement entry of a release's `requires` (L401)."""
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def pkg_entry(p, v):
    """A scan entry for package key `p` (a plain name or an (ecosystem, name) tuple)."""
    if isinstance(p, str):
        return {"package": p, "version": v}
    return {"ecosystem": p[0], "package": p[1], "version": v}


# versions ---------------------------------------------------------------------
VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")


@functools.lru_cache(maxsize=None)
def vt(v: str) -> tuple:
    m = VERSION_RE.fullmatch(v)
    assert m, v
    return tuple(int(x) for x in m.groups())


def inside(version: str, ranges: list) -> bool:
    x = vt(version)
    for r in ranges:
        lo, hi = r["introduced"], r["fixed"]
        if (lo is None or x >= vt(lo)) and (hi is None or x < vt(hi)):
            return True
    return False


def tier(severity: int) -> int:
    if severity >= 90:
        return 7
    if severity >= 70:
        return 30
    if severity >= 40:
        return 90
    return 180


def canonical(obj) -> str:
    return jsonlib.dumps(obj, sort_keys=True, separators=(",", ":"))


# container control --------------------------------------------------------------
def restart_service():
    """Kill the container without a chance to shut down and wait for /health (L024, L029)."""
    assert RESTART_CMD, "RESTART_CMD is not set"
    subprocess.run(RESTART_CMD, shell=True, check=True, capture_output=True, timeout=120)
    deadline = time.monotonic() + 60
    while True:
        try:
            if httpx.get(f"{BASE_URL}/health", timeout=2).status_code == 200:
                return time.monotonic() - (deadline - 60)
        except httpx.HTTPError:
            pass
        assert time.monotonic() < deadline, "no healthy /health within 60 s of restart"
        time.sleep(0.2)

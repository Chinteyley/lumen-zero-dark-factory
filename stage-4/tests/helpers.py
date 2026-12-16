"""Shared helpers for the core's tests: an in-process service and a small fleet."""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.service import Raw, Service  # noqa: E402  pylint: disable=wrong-import-position

FEED, SCANNER, OPS = "feed-token", "scanner-token", "ops-token"
_keys = itertools.count(1)


def fleet_body():
    """Two teams, three deployments: d1 (t1, crit 3, windows [0]), d2 (t2, crit 5, [0, 3]),
    d3 (t1, crit 1, every day)."""
    return {
        "teams": [{"team_id": "t1", "token": "team-t1"}, {"team_id": "t2", "token": "team-t2"}],
        "deployments": [
            {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0]},
            {"deployment_id": "d2", "team_id": "t2", "criticality": 5, "windows": [3, 0]},
            {"deployment_id": "d3", "team_id": "t1", "criticality": 1,
             "windows": [0, 1, 2, 3, 4, 5, 6]}],
        "feed_token": FEED, "scanner_token": SCANNER, "ops_token": OPS}


class Client:
    """Calls the service in process, as HTTP would."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.service = Service(str(data_dir))

    def restart(self):
        """A new process over the same data directory."""
        self.service = Service(str(self.data_dir))

    def call(self, method, path, token=None, body=None, key=None, query="", raw=None):
        """(status, answer) of one request. `key=None` on a POST uses a fresh key; pass
        `key=False` to send none."""
        data = raw if raw is not None else (b"" if body is None else json.dumps(body).encode())
        if method == "POST" and key is None and not path.startswith("/_test/"):
            key = f"key-{next(_keys)}"
        keys = [] if key in (None, False) else [key]
        status, answer = self.service.handle(
            method, path, query, None if token is None else f"Bearer {token}", keys, data)
        if isinstance(answer, Raw):
            answer = json.loads(answer.data)
        return status, answer

    def post(self, path, token, body, key=None):
        """POST."""
        return self.call("POST", path, token, body, key)

    def get(self, path, token, query=""):
        """GET."""
        return self.call("GET", path, token, query=query)

    def reset(self, body=None):
        """POST /_test/reset."""
        return self.call("POST", "/_test/reset", body=fleet_body() if body is None else body)

    # --- the usual calls -------------------------------------------------------------------

    def release(self, version, day=0, package="libz"):
        """Publish a release."""
        return self.post("/releases", FEED, {"package": package, "version": version, "day": day})

    def advise(self, advisory_id="A1", day=0, **fields):
        """Publish an advisory (libz [1.0.0, 1.2.0), severity 75 unless overridden)."""
        body = {"advisory_id": advisory_id, "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                "severity": 75, "likelihood": 100, "day": day}
        body.update(fields)
        return self.post("/advisories", FEED, body)

    def scan(self, deployment_id, day=0, **running):
        """Report what a deployment runs."""
        packages = [{"package": p, "version": v} for p, v in sorted(running.items())]
        return self.post(f"/deployments/{deployment_id}/scans", SCANNER,
                         {"day": day, "packages": packages})

    def plan(self, day=0, slots=1):
        """Ask for a plan."""
        return self.post("/plans", OPS, {"day": day, "slots": slots})

    def exposures(self, token=OPS, query=""):
        """GET /exposures, the list only."""
        status, answer = self.get("/exposures", token, query)
        assert status == 200, answer
        return answer["exposures"]


def code(answer):
    """The error code of an error answer."""
    return answer["error"]["code"]

"""Migrate a partial quarter between two real HTTP service processes (L590–595).

Set STAGE3_ROOT to use a stage 3 checkout outside the current repository. Neither
service writes bytecode or stores logs in its checkout.
"""
from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

CURRENT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("STAGE3_ROOT", CURRENT.parent / "stage-3"))
LAST = 11


@contextmanager
def running(root, directory):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, PORT=str(port), DATA_DIR=str(directory))
    child = subprocess.Popen([sys.executable, "-B", "-m", "app"], env=env, cwd=root)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and child.poll() is None:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                connection.request("GET", "/health")
                response = connection.getresponse()
                response.read()
                assert response.status == 200
                break
            except ConnectionRefusedError:
                connection.close()
                time.sleep(0.02)
        else:
            raise AssertionError(f"service in {root} failed to start")
        try:
            yield connection
        finally:
            connection.close()
    finally:
        child.kill()
        child.wait()


def request(client, path, token=None, body=None, key=None, expected=200):
    """Return wire bytes so checking a retry never reserializes the response."""
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
    client.request("POST" if body is not None else "GET", path, body, headers)
    reply = client.getresponse()
    data = reply.read()
    assert reply.status == expected, (path, reply.status, expected)
    return data


def scan(day, version):
    return {"day": day, "packages": [{"package": "core", "version": version},
                                     {"package": "api", "version": "1.0.0"}]}


def play(client, tokens, records):
    """Twelve days, two deployments, planned upgrades, caller rotation and refusals."""
    reset = {"teams": [{"team_id": "t", "token": tokens["team"]}],
             "deployments": [{"deployment_id": dep, "team_id": "t", "criticality": 3,
                              "windows": list(range(7))} for dep in ("blue", "green")],
             **{role + "_token": tokens[role] for role in ("ops", "scanner", "feed")}}
    request(client, "/_test/reset", body=reset, expected=204)

    def post(path, role, body, status=200):
        key = f"quarter-{len(records)}"
        wire = request(client, path, tokens[role], body, key, status)
        records.append((path, role, body, key, status, wire))
        return json.loads(wire)

    for version in ("1.0.0", "1.1.0", "2.0.0"):
        post("/releases", "feed", {"day": 0, "package": "core", "version": version}, 201)
    post("/releases", "feed", {"day": 0, "package": "api", "version": "1.0.0",
                               "requires": [{"package": "core", "range": {
                                   "introduced": "1.0.0", "fixed": None}}]}, 201)
    for dep in ("blue", "green"):
        post(f"/deployments/{dep}/scans", "scanner", scan(0, "1.0.0"))
    rotation = {3: "feed", 4: "scanner", 5: "team"}
    for day in range(LAST + 1):
        if day == 1:
            post("/advisories", "feed", {"day": day, "package": "core", "advisory_id": "A",
                                         "ranges": [{"introduced": None, "fixed": "2.0.0"}],
                                         "severity": 70, "likelihood": 150}, 201)
            post("/freezes", "team", {"deployment_id": "green", "day": day,
                                       "from": day, "until": LAST}, 201)
        if day == 2:
            post("/deployments/blue/scans", "scanner", scan(day, "2.0.0"))
        if day in rotation:
            role = rotation[day]
            target = {"team_id": "t"} if role == "team" else {"role": role}
            replacement = secrets.token_hex(16)
            post("/tokens", "ops", {**target, "day": day, "token": replacement})
            tokens[role] = replacement
        if day == 6:
            post("/advisories/A/exploited", "feed", {"day": day})
        if day == 7:
            post("/deployments/green/changes", "ops", {"day": day, "criticality": 5})
        if day == 8:
            post("/deployments/green/scans", "scanner", scan(day, "1.1.0"))
        plan = post("/plans", "ops", {"day": day, "slots": 1}, 201)["plan"]
        if day == 1:
            assert plan["upgrades"] == [{"deployment_id": "blue", "ecosystem": "plain",
                                         "package": "core", "version": "2.0.0"}]
    post("/plans", "ops", {"day": LAST, "slots": 1}, 409)
    post("/deployments/green/scans", "scanner", scan(LAST - 1, "2.0.0"), 409)
    # A refused future request must not advance the import floor.
    post("/advisories/A/exploited", "feed", {"day": LAST + 3}, 409)


def history(client, tokens, stage):
    observations = {}
    for day in range(LAST + 1):
        for path in ("/deployments/green", "/deployments/blue", "/summary", "/exposures"):
            query = f"{path}?as_of={day}"
            response = json.loads(request(client, query, tokens["ops"]))
            if stage == 4:
                for row in response.get("exposures", ()):
                    assert row.pop("accepted_until") is None
            observations[query] = response
    return observations


def verify_import(client, tokens, records, expected):
    for path, role, body, key, status, wire in records:
        assert request(client, path, tokens[role], body, key, status) == wire, (path, key)
        if "advisory" in json.loads(wire):
            assert b'"amended_day"' not in wire and b'"withdrawn_day"' not in wire
    assert history(client, tokens, 4) == expected
    for path in ("/summary", "/exposures"):
        query = f"{path}?as_of=1&known="
        request(client, query + str(LAST - 1), tokens["ops"], expected=422)
        at_floor = json.loads(request(client, query + str(LAST), tokens["ops"]))
        for row in at_floor.get("exposures", ()):
            assert row.pop("accepted_until") is None
        assert at_floor == expected[f"{path}?as_of=1"]
    answer = request(client, "/deployments/green/scans", tokens["scanner"],
                     scan(LAST - 1, "2.0.0"), "new-stale", 409)
    assert json.loads(answer)["error"]["code"] == "stale_time"


@pytest.mark.skipif(not (SOURCE / "app/service.py").is_file(), reason="requires stage 3 checkout")
def test_http_quarter_upgrade(tmp_path):
    tokens = {role: secrets.token_hex(16) for role in ("ops", "scanner", "feed", "team")}
    records = []
    with running(SOURCE, tmp_path / "source") as old:
        play(old, tokens, records)
        expected = history(old, tokens, 3)
        exported = request(old, "/_test/export")
        document = json.loads(exported)
        assert document["version"] == 3
        assert len(document["records"]) == len(records) + 1
    print(f"stage 3 days=0..{LAST} plans={LAST + 1} token rotations=3 keys={len(records)}")
    with running(CURRENT, tmp_path / "destination") as new:
        request(new, "/_test/import", body=exported, expected=204)
        verify_import(new, tokens, records, expected)
        print(f"stage 4 byte-identical replays={len(records)} as_of matches={len(expected)}"
              " scan below floor=409 stale_time known below/at floor=422/200")
        request(new, "/advisories/A/amendments", tokens["feed"],
                {"day": 12, "severity": 95,
                 "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}]}, "amend")
        request(new, "/acceptances", tokens["team"],
                {"day": 12, "deployment_id": "green", "advisory_id": "A", "until": 14},
                "accept", 201)
        request(new, "/deployments/green/scans", tokens["scanner"], scan(14, "1.1.0"), "latest")
        request(new, "/deployments/green/scans", tokens["scanner"], scan(13, "2.0.0"), "late")

        def rows(query):
            return json.loads(request(new, "/exposures?" + query, tokens["ops"]))["exposures"]

        before, = rows("as_of=13&known=13")
        assert (before["opened_day"], before["fix_by"], before["accepted_until"]) == (1, 8, 14)
        assert not before["overdue"] and before["via"] == ["api"]
        assert rows("as_of=13") == []
        reopened, = rows("as_of=14")
        assert (reopened["opened_day"], reopened["fix_by"], reopened["accepted_until"]) == (14, 21, 14)
        request(new, "/plans", tokens["ops"], {"day": 15, "slots": 1}, "next-plan", 201)
        assert rows("as_of=15")[0]["accepted_until"] is None
        assert json.loads(request(new, "/summary", tokens["ops"]))["risk"] == 5 * 95 * 10
    with running(CURRENT, tmp_path / "destination") as restarted:
        verify_import(restarted, tokens, records, expected)
        assert json.loads(request(restarted, "/summary", tokens["ops"]))["day"] == 15
    print("continued through day 15 with amendment, acceptance, late scan and plan"
          " | all earlier replays and history still match after restart")

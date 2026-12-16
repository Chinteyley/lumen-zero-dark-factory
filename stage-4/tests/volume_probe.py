"""Stage 4 dense-fleet latency probe. Run from stage-4: python3 tests/volume_probe.py.

All calls go through HTTP to a child process on loopback with its own durable log.
Latency includes response transfer, excludes client JSON encoding and decoding.
The full dimensions are fixed. Increase --late-per-day to stress log replay.
"""
from __future__ import annotations

import argparse
import collections
import http.client
import itertools
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
TEAMS, DEPLOYMENTS, PACKAGES, RELEASES, ADVISORIES, RUNNING, DAYS = 20, 300, 100, 3000, 600, 30, 180
LAG = 14
LIMITS = {"reset": 10, "import": 10, "restart": 60}


def dep(i):
    return f"d{i:03}"


def advisory(i):
    return f"a{i:03}"


def package(i, minor):
    return {"package": f"p{i:02}", "version": f"1.{minor}.0"}


class Probe:
    def __init__(self, directory):
        self.directory = directory
        self.times = collections.defaultdict(list)
        self.keys = itertools.count()
        self.process = self.client = None
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]

    def start(self):
        start = time.monotonic()
        self.process = subprocess.Popen([sys.executable, "-m", "app"], cwd=ROOT,
                                        env=dict(os.environ, DATA_DIR=self.directory,
                                                 PORT=str(self.port)))
        while time.monotonic() - start < 65 and self.process.poll() is None:
            self.client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=65)
            try:
                self.client.request("GET", "/health")
                response = self.client.getresponse()
                response.read()
                assert response.status == 200
                return time.monotonic() - start
            except ConnectionRefusedError:
                self.client.close()
                time.sleep(0.02)
        raise RuntimeError("child did not reach /health")

    def stop(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
        if self.client is not None:
            self.client.close()

    def request(self, label, path, role="ops", body=None, status=200, raw=False):
        headers = {"Authorization": f"Bearer {role}"}
        method = "GET"
        if body is not None:
            method = "POST"
            if not isinstance(body, bytes):
                body = json.dumps(body, separators=(",", ":")).encode()
            headers.update({"Idempotency-Key": str(next(self.keys)),
                            "Content-Type": "application/json"})
        start = time.monotonic()
        self.client.request(method, path, body, headers)
        response = self.client.getresponse()
        data = response.read()
        self.times[label].append(time.monotonic() - start)
        assert response.status == status, (label, path, response.status, data[:150])
        return data if raw or not data else json.loads(data)

    def report(self):
        breaches = []
        for label, values in sorted(self.times.items()):
            worst = max(values)
            limit = LIMITS.get(label, 1)
            if worst >= limit:
                breaches.append(label)
            print(f"{label:32} n={len(values):5} max={worst:.4f}s limit={limit}s")
        return breaches


def scan(probe, d, day, version, late=False):
    # All thirty packages stay installed. Version 29 of p00 closes its 20 advisories.
    packages = [package(i, version if i == 0 else day % 10) for i in range(RUNNING)]
    return probe.request("late scan" if late else "scan", f"/deployments/{dep(d)}/scans",
                         "scanner", {"day": day, "packages": packages})


def populate(probe):
    probe.request("reset", "/_test/reset", body={
        "teams": [{"team_id": f"t{i}", "token": f"team{i}"} for i in range(TEAMS)],
        "deployments": [{"deployment_id": dep(i), "team_id": f"t{i % TEAMS}",
                         "criticality": 1 + i % 5, "windows": list(range(7))}
                        for i in range(DEPLOYMENTS)],
        "feed_token": "feed", "scanner_token": "scanner", "ops_token": "ops"}, status=204)
    for i in range(RELEASES):
        probe.request("release", "/releases", "feed",
                      {**package(i % PACKAGES, i // PACKAGES), "day": 0}, 201)
    # Every advisory initially affects every deployment. Every package has a fix.
    for i in range(ADVISORIES):
        probe.request("publication", "/advisories", "feed", {
            "advisory_id": advisory(i), "package": f"p{i % RUNNING:02}", "day": 0,
            "severity": i % 101, "likelihood": i % 1001,
            "ranges": [{"introduced": None, "fixed": "1.29.0"}]}, 201)
    for d in range(DEPLOYMENTS):
        scan(probe, d, 0, 0)
    total = probe.request("summary current", "/summary")["open_exposures"]
    assert total == DEPLOYMENTS * ADVISORIES
    print(f"loaded {TEAMS} teams, {DEPLOYMENTS} deployments x {RUNNING} packages,"
          f" {PACKAGES} packages, {RELEASES} releases, {ADVISORIES} advisories,"
          f" {total} initial exposures", flush=True)


def summary(probe, day, known=None, immediate=False):
    query = {"as_of": day}
    if known is not None:
        query["known"] = known
    label = "summary as_of" + ("+known" if known is not None else "")
    if immediate:
        label += " post-scan"
    result = probe.request(label, "/summary?" + urlencode(query))
    assert result["day"] == day
    return result


def pages(probe, day, known, team=False, complete=False, immediate=False):
    """Check ordering, team filtering, cursor progress, page lengths and has_more."""
    query = {"as_of": day, "limit": 500}
    if known is not None:
        query["known"] = known
    role = "team0" if team else "ops"
    label = ("team" if team else "ops") + " exposures as_of"
    if known is not None:
        label += "+known"
    if immediate:
        label += " post-scan"
    count, previous = 0, None
    while True:
        page = probe.request(label, "/exposures?" + urlencode(query), role)
        rows = page["exposures"]
        assert len(rows) <= 500 and (not page["has_more"] or len(rows) == 500)
        for row in rows:
            key = row["deployment_id"], row["advisory_id"]
            assert previous is None or key > previous
            assert not team or int(key[0][1:]) % TEAMS == 0
            previous = key
        count += len(rows)
        if not page["has_more"] or (not complete and count >= 1000):
            return count
        query["after"] = "/".join(previous)


def mutate(probe, late_per_day):
    for day in range(DAYS):
        if day:
            # Keep p00 stable for a predictable late-scan check. Retire from the tail.
            for offset in range(5):
                i = 1 + ((day * 5 + offset) % 17) * RUNNING + day % 28
                probe.request("amendment", f"/advisories/{advisory(i)}/amendments", "feed",
                              {"day": day, "severity": (i + day) % 101,
                               "ranges": [{"introduced": None, "fixed": f"1.{14 + day % 16}.0"}]})
            if day % 7 == 0:
                i = ADVISORIES - day // 7
                probe.request("withdrawal", f"/advisories/{advisory(i)}/withdrawal",
                              "feed", {"day": day})
            i = day
            probe.request("flag", f"/advisories/{advisory(i)}/exploited", "feed",
                          {"day": day, "since": max(0, day - 9)})
            for offset in range(10):
                d = (day * 10 + offset) % DEPLOYMENTS
                probe.request("acceptance", "/acceptances", f"team{d % TEAMS}",
                              {"deployment_id": dep(d), "advisory_id": advisory(1 + offset),
                               "day": day, "until": day + 30}, 201)
            # A later effective scan for some deployments splits the corrected interval.
            for d in range(day % 50, DEPLOYMENTS, 50):
                scan(probe, d, day, 1)
        if day >= LAG:
            past = day - LAG
            check = past % 12 == 0 or day == DAYS - 1
            if check:
                before = summary(probe, past)
                assert before == summary(probe, past, day - 1)
                assert before == summary(probe, past, day)
            for offset in range(late_per_day):
                # d000 is first on check days so the first ops and team pages also change.
                d = (offset + (0 if check else day * late_per_day)) % DEPLOYMENTS
                scan(probe, d, past, 29 if (past // 12 + offset) % 2 == 0 else 2, late=True)
                if check and offset == 0:
                    assert summary(probe, past, day - 1, True) == before
                    after = summary(probe, past, day, True)
                    assert after == summary(probe, past, immediate=True)
                    if past == 0:
                        assert before["open_exposures"] - after["open_exposures"] == 20
                    for team in (False, True):
                        pages(probe, past, day - 1, team, immediate=True)
                        pages(probe, past, day, team, immediate=True)
        if day in (0, 45, 90, 135, DAYS - 1):
            plan = probe.request("plans", "/plans", body={"day": day, "slots": 1000},
                                 status=201)["plan"]
            assert len(plan["upgrades"]) == 1000
            print(f"day {day} plan OK, {len(probe.times['late scan'])} late scans", flush=True)


def exercise(probe, late_per_day):
    probe.start()
    populate(probe)
    mutate(probe, late_per_day)
    # Read every day twice after all corrections, sampling two pages at each scope.
    for day in range(DAYS):
        for cutoff in (None, min(day + day % LAG, DAYS - 1)):
            total = summary(probe, day, cutoff)
            complete = day == DAYS - 1
            count = pages(probe, day, cutoff, complete=complete)
            if complete:
                assert count == total["open_exposures"]
            pages(probe, day, cutoff, team=True, complete=complete)
    exported = probe.request("export", "/_test/export", raw=True)
    print(f"export bytes={len(exported)}", flush=True)
    prior = summary(probe, 120, 121)
    probe.stop()
    probe.times["restart"].append(probe.start())
    assert probe.request("export", "/_test/export", raw=True) == exported
    assert summary(probe, 120, 121) == prior
    probe.request("import", "/_test/import", body=exported, status=204)
    assert probe.request("export", "/_test/export", raw=True) == exported
    assert summary(probe, 120, 121) == prior


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--late-per-day", type=int, default=30, choices=range(1, DEPLOYMENTS + 1),
                        metavar="1..300")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        probe = Probe(directory)
        try:
            exercise(probe, args.late_per_day)
        finally:
            probe.stop()
            breaches = probe.report()
        if breaches:
            raise SystemExit(f"latency breaches: {breaches}")
        print("PASS: all deadlines, pagination, knowledge checks and full-log round trips")


if __name__ == "__main__":
    main()

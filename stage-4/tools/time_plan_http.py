"""Time POST /plans through a running service at a dense state (default 180k open).

It builds the state through the API: 30 packages with 3,000 releases, 600 advisories, and 300 deployments that run that package, every day a window. Then it asks for a
plan with slots=1000 on several days and prints each response time and the open exposure count
from GET /summary. It resets the service, so point it only at a test instance.

    python stage-3/tools/time_plan_http.py --url http://127.0.0.1:18082 [--case 4] [--plans 5]
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import stress_planner  # noqa: E402  pylint: disable=wrong-import-position


def vs(t):
    return ".".join(str(x) for x in t)


class Client:
    """Keep-alive JSON client (standard library)."""

    def __init__(self, url):
        parsed = urlparse(url)
        self.conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=30)
        self.sequence = 0

    def call(self, method, path, body=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if method == "POST" and not path.startswith("/_test/"):
            self.sequence += 1
            headers["Idempotency-Key"] = f"tp-{self.sequence}"
        data = None if body is None else json.dumps(body)
        started = time.perf_counter()
        self.conn.request(method, path, body=data, headers=headers)
        resp = self.conn.getresponse()
        raw = resp.read()
        took = time.perf_counter() - started
        return resp.status, (json.loads(raw) if raw else None), took


def main() -> int:  # pylint: disable=too-many-locals
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--case", type=int, default=len(stress_planner.CASES) - 1,
                        help="index into stress_planner.CASES (default: the densest)")
    parser.add_argument("--plans", type=int, default=5)
    args = parser.parse_args()
    name, shape = stress_planner.CASES[args.case]
    deployments, advisories, _, releases, *extra = stress_planner.build(*shape)
    requires = extra[0] if extra else {}
    c = Client(args.url)
    feed, scanner, ops = "feed-tok", "scanner-tok", "ops-tok"
    status, _, _ = c.call("POST", "/_test/reset", {
        "teams": [{"team_id": "t1", "token": "team-tok"}],
        "deployments": [{"deployment_id": d, "team_id": "t1", "criticality": row["criticality"],
                         "windows": sorted(row["windows"])} for d, row in deployments.items()],
        "feed_token": feed, "scanner_token": scanner, "ops_token": ops})
    assert status == 204, status
    started = time.perf_counter()
    for package, versions in releases.items():
        for v in versions:
            needs = [{"package": q[1], "range": {
                "introduced": vs(lo) if lo is not None else None,
                "fixed": vs(hi) if hi is not None else None}}
                     for q, (lo, hi) in requires.get(package, {}).get(v, ())]
            status, answer, _ = c.call("POST", "/releases", {
                "ecosystem": package[0], "package": package[1], "version": vs(v),
                "day": 0, "requires": needs}, feed)
            assert status == 201, answer
    for aid, a in advisories.items():
        status, answer, _ = c.call("POST", "/advisories", {
            "advisory_id": aid, "ecosystem": a["package"][0], "package": a["package"][1],
            "ranges": [{"introduced": None if lo is None else vs(lo),
                        "fixed": None if hi is None else vs(hi)} for lo, hi in a["ranges"]],
            "severity": a["severity"], "likelihood": a["likelihood"], "day": 0}, feed)
        assert status == 201, answer
    for did, row in deployments.items():
        status, answer, _ = c.call("POST", f"/deployments/{did}/scans", {
            "day": 0, "packages": [{"ecosystem": p[0], "package": p[1], "version": vs(v)}
                                   for p, v in sorted(row["packages"].items())]}, scanner)
        assert status == 200, answer
    _, summary, _ = c.call("GET", "/summary", token=ops)
    print(f"{name}: state built in {time.perf_counter() - started:.1f} s; "
          f"open exposures {summary['open_exposures']}")
    times = []
    for day in range(args.plans):
        status, answer, took = c.call("POST", "/plans", {"day": day, "slots": 1000}, ops)
        assert status == 201, answer
        times.append(took)
        print(f"  POST /plans day {day}: {took * 1000:.1f} ms, "
              f"{len(answer['plan']['upgrades'])} upgrades")
    print(f"slowest POST /plans {max(times) * 1000:.1f} ms, median "
          f"{sorted(times)[len(times) // 2] * 1000:.1f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())

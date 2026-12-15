"""Plan latency at a dense state (about 57k open exposures), as the lead asked for the
planner review. Opt in with ACCEPT_DENSE=1.

State: 300 deployments x 10 packages, 10 packages x 300 releases, 600 advisories x 3 ranges.
Nothing is carried out between plans, so every plan sees the full density.
"""
from __future__ import annotations

import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

import helpers as h

pytestmark = pytest.mark.skipif(os.environ.get("ACCEPT_DENSE") != "1",
                                reason="set ACCEPT_DENSE=1 for the dense-state plan timing")


@pytest.mark.parametrize("width,floor", [(40, 50000), (300, 120000)],
                         ids=["dense-60k", "extreme-150k"])
def test_dense_state_plan_latency(width, floor):
    """width 40 gives ~60k open exposures (the builder's dense state); width 300 gives
    ~153k, near the 180k ceiling of 300 deployments x 600 advisories."""
    rng = random.Random(11)
    deps = [{"deployment_id": f"dep{i:03d}", "team_id": f"team{i % 20:02d}",
             "criticality": rng.randint(1, 5), "windows": [0, 1, 2, 3, 4, 5, 6]}
            for i in range(300)]
    body = {"teams": [{"team_id": f"team{i:02d}", "token": f"tok-{i:02d}"} for i in range(20)],
            "deployments": deps, "feed_token": h.FEED, "scanner_token": h.SCANNER,
            "ops_token": h.OPS}
    assert httpx.post(f"{h.BASE_URL}/_test/reset", json=body, timeout=10).status_code == 204
    pkgs = [f"pkg{i}" for i in range(10)]
    versions = [f"{1 + j // 100}.{j % 100}.0" for j in range(300)]

    def post(token, path, payload, timeout=h.TIMEOUT):
        with httpx.Client(base_url=h.BASE_URL, timeout=timeout) as c:
            t = time.monotonic()
            r = c.post(path, json=payload, headers={"Authorization": f"Bearer {token}",
                                                    "Idempotency-Key": h.new_key()})
            return r, time.monotonic() - t

    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda pv: post(h.FEED, "/releases",
                                           {"package": pv[0], "version": pv[1], "day": 0}),
                           [(p, v) for p in pkgs for v in versions]))
    assert all(r.status_code == 201 for r, _ in rs)
    advs = []
    for i in range(600):
        rngs = []
        for _ in range(3):
            lo = rng.randrange(0, 150)
            hi = rng.randrange(lo + 1, 300) if width >= 300 else min(300, lo + rng.randrange(1, width))
            rngs.append({"introduced": versions[lo], "fixed": versions[hi]})
        advs.append({"advisory_id": f"ADV{i:04d}", "package": pkgs[i % 10], "ranges": rngs,
                     "severity": rng.choice([20, 45, 75, 95]), "likelihood": 100, "day": 0})
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda a: post(h.FEED, "/advisories", a), advs))
    assert all(r.status_code == 201 for r, _ in rs)
    scans = [(d["deployment_id"], [{"package": p, "version": versions[rng.randrange(40, 160)]}
                                   for p in pkgs]) for d in deps]
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda s: post(h.SCANNER, f"/deployments/{s[0]}/scans",
                                          {"day": 0, "packages": s[1]}), scans))
    assert all(r.status_code == 200 for r, _ in rs)
    with httpx.Client(base_url=h.BASE_URL, timeout=h.TIMEOUT,
                      headers={"Authorization": f"Bearer {h.OPS}"}) as ops:
        summary = ops.get("/summary").json()
    print(f"\nopen exposures: {summary['open_exposures']}")
    assert summary["open_exposures"] >= floor, "state not dense enough for this check"

    times, sizes = [], []
    for day, slots in enumerate([1000, 1000, 500, 100, 20, 1, 0, 1000, 300, 1000], start=1):
        r, dt = post(h.OPS, "/plans", {"day": day, "slots": slots}, timeout=5)
        assert r.status_code == 201, h.describe(r)
        times.append(dt)
        sizes.append(len(r.json()["plan"]["upgrades"]))
    xs = sorted(times)
    print(f"plan seconds: p50={xs[len(xs) // 2]:.3f} max={xs[-1]:.3f}; upgrades {sizes}")
    reads = {}
    with httpx.Client(base_url=h.BASE_URL, timeout=5,
                      headers={"Authorization": f"Bearer {h.OPS}"}) as ops:
        for label, path, params in (("summary", "/summary", None),
                                    ("exposures", "/exposures", {"limit": 500}),
                                    ("exposures(after)", "/exposures",
                                     {"limit": 500, "after": "dep299/ADV0000"}),
                                    ("export", "/_test/export", None)):
            t = time.monotonic()
            r = ops.get(path, params=params)
            reads[label] = time.monotonic() - t
            assert r.status_code == 200, h.describe(r)
    with httpx.Client(base_url=h.BASE_URL, timeout=5,
                      headers={"Authorization": "Bearer tok-03"}) as team:
        t = time.monotonic()
        assert team.get("/exposures", params={"limit": 500}).status_code == 200
        reads["exposures(team)"] = time.monotonic() - t
    print("reads seconds: " + ", ".join(f"{k}={v:.3f}" for k, v in reads.items()))
    assert xs[-1] < 1.0, f"L027: slowest plan {xs[-1]:.3f} s at {summary['open_exposures']} " \
                         "open exposures"
    assert max(reads.values()) < 1.0, f"L027: {reads}"

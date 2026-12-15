"""Full data volume (L026), per-request latency (L027) and restart time (L024).

Opt in with ACCEPT_VOLUME=1; it sends several thousand requests. With RESTART_CMD set it
also kills the container at full volume and times the first healthy response.
"""
from __future__ import annotations

import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

import helpers as h
from helpers import ok
from model import Model

pytestmark = [pytest.mark.volume,
              pytest.mark.skipif(os.environ.get("ACCEPT_VOLUME") != "1",
                                 reason="set ACCEPT_VOLUME=1 for the full-volume run")]

TEAMS, DEPS, PKGS, RELS_PER_PKG, ADVS, PKGS_PER_DEP, DAYS = 20, 300, 100, 30, 600, 30, 180


class Timer:
    def __init__(self):
        self.slowest = {}
        self.all = {}

    def call(self, label, fn, *a, **kw):
        t = time.monotonic()
        r = fn(*a, **kw)
        dt = time.monotonic() - t
        self.all.setdefault(label, []).append(dt)
        if dt > self.slowest.get(label, (0, None))[0]:
            self.slowest[label] = (dt, r.status_code)
        return r


def test_full_volume_latency():
    rng = random.Random(7)
    body = {"teams": [{"team_id": f"team{i:02d}", "token": f"tok-team{i:02d}"}
                      for i in range(TEAMS)],
            "deployments": [{"deployment_id": f"dep{i:03d}", "team_id": f"team{i % TEAMS:02d}",
                             "criticality": rng.randint(1, 5),
                             "windows": rng.sample(range(7), rng.randint(1, 3))}
                            for i in range(DEPS)],
            "feed_token": h.FEED, "scanner_token": h.SCANNER, "ops_token": h.OPS}
    t = Timer()
    with httpx.Client(base_url=h.BASE_URL, timeout=h.LONG_TIMEOUT) as c:
        r = t.call("reset", c.post, "/_test/reset", json=body)
        assert r.status_code == 204
    m = Model(body)
    pkgs = [f"pkg{i:03d}" for i in range(PKGS)]
    versions = [f"{1 + j // 10}.{j % 10}.0" for j in range(RELS_PER_PKG)]

    clients = {}

    def client(token):
        return httpx.Client(base_url=h.BASE_URL, timeout=h.TIMEOUT,
                            headers={"Authorization": f"Bearer {token}"})

    def post(token, label, path, payload):
        with client(token) as c:
            return t.call(label, c.post, path, json=payload,
                          headers={"Idempotency-Key": h.new_key()})

    # releases at day 0 (only the first 20 per package; 10 more arrive over the quarter)
    first = [(p, v) for p in pkgs for v in versions[:20]]
    later = [(p, v) for p in pkgs for v in versions[20:]]
    rng.shuffle(later)
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda pv: post(h.FEED, "release", "/releases",
                                           {"package": pv[0], "version": pv[1], "day": 0}),
                           first))
    assert all(r.status_code == 201 for r in rs)
    for p, v in first:
        m.release(p, v, 0)
    advs = []
    for i in range(ADVS):
        p = pkgs[i % PKGS]
        lo = rng.randrange(0, 25)
        hi = rng.randrange(lo + 1, 30)
        rngs = [{"introduced": versions[lo], "fixed": versions[hi]}]
        advs.append((f"ADV{i:04d}", p, rngs, rng.choice([20, 45, 75, 95])))
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda a: post(h.FEED, "advisory", "/advisories", {
            "advisory_id": a[0], "package": a[1], "ranges": a[2], "severity": a[3],
            "likelihood": 100, "day": 0}), advs))
    assert all(r.status_code == 201 for r in rs)
    for a in advs:
        m.advise(a[0], a[1], a[2], a[3], 0)
    running = {}
    for d in m.deps:
        running[d] = {p: rng.choice(versions[:20]) for p in rng.sample(pkgs, PKGS_PER_DEP)}
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda d: post(h.SCANNER, "scan", f"/deployments/{d}/scans", {
            "day": 0, "packages": [{"package": p, "version": v}
                                   for p, v in running[d].items()]}), list(m.deps)))
    assert all(r.status_code == 200 for r in rs)
    for d in m.deps:
        m.scan(d, running[d], 0)

    ops = client(h.OPS)
    try:
        for day in range(1, DAYS):
            for p, v in later[:6]:
                assert post(h.FEED, "release", "/releases",
                            {"package": p, "version": v, "day": day}).status_code == 201
                m.release(p, v, day)
            later = later[6:]
            if day % 9 == 0:
                aid = advs[rng.randrange(len(advs))][0]
                if m.advisories[aid]["exploited_day"] is None:
                    assert post(h.FEED, "flag", f"/advisories/{aid}/exploited",
                                {"day": day}).status_code == 200
                    m.flag(aid, day)
            r = post(h.OPS, "plan", "/plans", {"day": day, "slots": 40})
            assert r.status_code == 201, h.describe(r)
            plan = r.json()["plan"]
            m.check_plan(plan, day, 40)
            m.accept(day)
            for d, run in m.carry_out(plan, day).items():
                assert post(h.SCANNER, "scan", f"/deployments/{d}/scans", {
                    "day": day, "packages": [{"package": p, "version": v}
                                             for p, v in run.items()]}).status_code == 200
                m.scan(d, run, day)
            s = t.call("summary", ops.get, "/summary")
            assert s.status_code == 200 and s.json() == m.summary(), day
            if day % 30 == 0 or day == DAYS - 1:
                got, after = [], None
                while True:
                    q = {"limit": 500, **({"after": after} if after else {})}
                    page = t.call("exposures", ops.get, "/exposures", params=q).json()
                    got += page["exposures"]
                    if not page["has_more"]:
                        break
                    after = f"{got[-1]['deployment_id']}/{got[-1]['advisory_id']}"
                assert got == m.exposures()
                with client("tok-team03") as tc:
                    r = t.call("exposures(team)", tc.get, "/exposures",
                               params={"limit": 500})
                    assert r.status_code == 200
                r = t.call("export", httpx.get, f"{h.BASE_URL}/_test/export",
                           timeout=h.LONG_TIMEOUT)
                assert r.status_code == 200
        assert not later, f"{len(later)} releases never sent: the run is below full volume"
        doc = r.json()
        imp = t.call("import", httpx.post, f"{h.BASE_URL}/_test/import", json=doc,
                     timeout=h.LONG_TIMEOUT)
        assert imp.status_code == 204
        assert ops.get("/summary").json() == m.summary()
        if h.RESTART_CMD:
            took = h.restart_service()
            t.slowest["restart_to_healthy"] = (took, 200)
            assert took < 60
            assert ops.get("/summary", timeout=h.TIMEOUT).json() == m.summary()
    finally:
        ops.close()
        print("\nper kind: count, p50, p99, max (s):")
        for k, (dt, code) in sorted(t.slowest.items()):
            xs = sorted(t.all.get(k, [dt]))
            p50 = xs[len(xs) // 2]
            p99 = xs[min(len(xs) - 1, (len(xs) * 99) // 100)]
            print(f"  {k:20s} n={len(xs):5d} p50={p50:.3f} p99={p99:.3f} max={dt:.3f} ({code})")
    limits = {"reset": 10, "import": 10, "restart_to_healthy": 60}
    late = {k: v[0] for k, v in t.slowest.items() if v[0] > limits.get(k, 1.0)}
    assert not late, f"L027: requests over their limit: {late}"

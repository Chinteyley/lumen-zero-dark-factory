"""Day-0 scan latency at full volume (L025-L027), white-box probe.
  python scan_burst_s3.py <base-url> [THREADS ...]
Resets with 300 deployments, posts 2,000 releases and 600 advisories as test_volume.py does,
then scans all 300 deployments (30 packages each) with THREADS requests in flight, each on a
new connection. Prints per-burst p50/p99/max; a second reset precedes each burst."""
import random
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

BASE = sys.argv[1].rstrip("/")
BURSTS = [int(x) for x in sys.argv[2:]] or [1, 16, 50]
FEED, SCANNER, OPS = "feed-tok", "scan-tok", "ops-tok"


def post(token, path, payload):
    with httpx.Client(base_url=BASE, timeout=30) as c:
        t = time.monotonic()
        r = c.post(path, json=payload, headers={"Authorization": f"Bearer {token}",
                                                "Idempotency-Key": uuid.uuid4().hex})
        return time.monotonic() - t, r.status_code


for threads in BURSTS:
    rng = random.Random(7)
    body = {"teams": [{"team_id": f"team{i:02d}", "token": f"tok-team{i:02d}"} for i in range(20)],
            "deployments": [{"deployment_id": f"dep{i:03d}", "team_id": f"team{i % 20:02d}",
                             "criticality": rng.randint(1, 5),
                             "windows": rng.sample(range(7), rng.randint(1, 3))} for i in range(300)],
            "feed_token": FEED, "scanner_token": SCANNER, "ops_token": OPS}
    assert httpx.post(f"{BASE}/_test/reset", json=body, timeout=30).status_code == 204
    pkgs = [f"pkg{i:03d}" for i in range(100)]
    versions = [f"{1 + j // 10}.{j % 10}.0" for j in range(30)]
    with ThreadPoolExecutor(16) as pool:
        rs = list(pool.map(lambda pv: post(FEED, "/releases", {"package": pv[0], "version": pv[1],
                                                               "day": 0}),
                           [(p, v) for p in pkgs for v in versions[:20]]))
    assert all(s == 201 for _, s in rs)
    advs = []
    for i in range(600):
        lo = rng.randrange(0, 25)
        hi = rng.randrange(lo + 1, 30)
        advs.append({"advisory_id": f"ADV{i:04d}", "package": pkgs[i % 100], "likelihood": 100,
                     "ranges": [{"introduced": versions[lo], "fixed": versions[hi]}],
                     "severity": rng.choice([20, 45, 75, 95]), "day": 0})
    with ThreadPoolExecutor(16) as pool:
        assert all(s == 201 for _, s in pool.map(lambda a: post(FEED, "/advisories", a), advs))
    scans = [(f"dep{i:03d}", {"day": 0, "packages": [
        {"package": p, "version": rng.choice(versions[:20])} for p in rng.sample(pkgs, 30)]})
        for i in range(300)]
    with ThreadPoolExecutor(threads) as pool:
        rs = list(pool.map(lambda s: post(SCANNER, f"/deployments/{s[0]}/scans", s[1]), scans))
    assert all(s == 200 for _, s in rs), {s for _, s in rs}
    ts = sorted(t for t, _ in rs)
    print(f"scans in flight {threads:>3}: p50={ts[len(ts) // 2]:.3f} "
          f"p99={ts[int(len(ts) * 0.99)]:.3f} max={ts[-1]:.3f} total={sum(ts):.1f}s-of-latency")

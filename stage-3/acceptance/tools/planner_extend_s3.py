"""Latency of the S3-E shared-target extension at full volume (white-box timing tool).
  python planner_extend_s3.py <stage-3> [D N V REQS SLOTS]
D deployments run N wren packages each. Deployment d0 runs version 1, which one advisory
per package covers, so the plan's first pass pays one shared target per package. Every other
deployment runs an older clean version, so the extension may move all of them (D-1)*N times.
Every release requires REQS other packages with an always-true range."""
import os
import sys
import time

sys.path.insert(0, os.path.abspath(sys.argv[1]))
from app import planner  # noqa: E402

D, N, V, REQS, SLOTS = (int(x) for x in (sys.argv[2:7] or [300, 30, 100, 10, 30]))
pk = [("wren", f"p{i:02d}") for i in range(N)]
releases = {p: [(v,) for v in range(1, V + 1)] for p in pk}
requires = {p: {(v,): tuple((pk[(i + k) % N], (None, None)) for k in range(1, REQS + 1))
                for v in range(1, V + 1)} for i, p in enumerate(pk)}
deployments = {}
for d in range(D):
    run = {p: (1,) if d == 0 else (2 + (d + i) % (V // 2),) for i, p in enumerate(pk)}
    deployments[f"d{d:03d}"] = {"criticality": 1 + d % 5, "windows": frozenset(range(7)),
                                "frozen": False, "packages": run}
advisories = {f"A{i:02d}": {"package": p, "ranges": [(None, (2,))], "severity": 95,
                            "likelihood": 10, "published_day": 0, "exploited_day": None}
              for i, p in enumerate(pk)}
exposures = [{"deployment_id": "d000", "advisory_id": f"A{i:02d}", "package": p,
              "opened_day": 0, "fix_by": 30} for i, p in enumerate(pk)]
for policy in ("improved", "starting"):
    if policy == "starting":
        os.environ["PLANNER_POLICY"] = "starting"
    started = time.perf_counter()
    ups = planner.make_plan(1, SLOTS, deployments, advisories, exposures, releases, requires)
    took = time.perf_counter() - started
    print(f"D={D} N={N} V={V} reqs={REQS} slots={SLOTS} policy={policy}: "
          f"{len(ups)} upgrades in {took:.3f} s")

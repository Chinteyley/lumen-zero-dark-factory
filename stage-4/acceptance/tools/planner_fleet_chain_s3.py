"""Adversarial planner timing at fleet scale (L027/L476): `D` deployments each run the chain of
planner_chain_s3 (N wren packages, V versions) plus one private package, so no two scans are
equal; every deployment has the exposure; slots are one short of a chain on each.

  python planner_fleet_chain_s3.py <stage-3 dir> D N V SLOTS [starting]
"""
import os
import sys
import time

sys.path.insert(0, os.path.abspath(sys.argv[1]))
from app import planner  # noqa: E402

nd, n, nv, slots = (int(x) for x in sys.argv[2:6])
if "starting" in sys.argv[6:]:
    os.environ["PLANNER_POLICY"] = "starting"
P = [("wren", f"p{i:02d}") for i in range(n)]
releases = {p: list(range(1, nv + 1)) for p in P}
requires = {}
for i, p in enumerate(P):
    nxt = P[i + 1] if i + 1 < n else None
    requires[p] = {v: (() if nxt is None else ((nxt, (1, 2) if v == 1 else (2, None)),))
                   for v in range(1, nv + 1)}
deployments, exposures = {}, []
for d in range(nd):
    own = ("wren", f"own{d:03d}")
    releases[own] = [1]
    requires[own] = {1: ()}
    did = f"d{d:03d}"
    deployments[did] = {"criticality": 1 + d % 5, "windows": frozenset(range(7)), "frozen": False,
                        "packages": {**{p: 1 for p in P}, own: 1}}
    exposures.append({"deployment_id": did, "advisory_id": "A1", "package": P[-1],
                      "opened_day": 0, "fix_by": 7})
advisories = {"A1": {"package": P[-1], "ranges": [(None, 2)], "severity": 95, "likelihood": 900,
                     "published_day": 0, "exploited_day": 0}}
t = time.monotonic()
out = planner.make_plan(1, slots, deployments, advisories, exposures, releases, requires)
print(f"D={nd} N={n} V={nv} slots={slots} policy={os.environ.get('PLANNER_POLICY', 'improved')}:"
      f" {len(out)} upgrades in {time.monotonic() - t:.3f} s")

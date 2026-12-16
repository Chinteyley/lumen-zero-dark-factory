"""Adversarial planner timing (L027/L476): one deployment runs a chain of N wren packages
p0 -> p1 -> ... -> p(N-1); version 1 of each requires the next at exactly 1, versions 2..V
require the next at 2 or newer; an advisory covers p(N-1) below 2. Closing it needs all N
packages moved together (N slots, wren, one deployment). With N-1 slots no set fits.

  python planner_chain_s3.py <stage-3 dir> N V SLOTS [starting] [blocked]

blocked: p0 has no release newer than 1, so no set closes the exposure whatever the slots
(the search must fail without trying every version combination below it).
"""
import os
import sys
import time

sys.path.insert(0, os.path.abspath(sys.argv[1]))
from app import planner  # noqa: E402

n, nv, slots = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
flags = set(sys.argv[5:])
if "starting" in flags:
    os.environ["PLANNER_POLICY"] = "starting"
P = [("wren", f"p{i:02d}") for i in range(n)]
releases = {p: list(range(1, nv + 1)) for p in P}
if "blocked" in flags:
    releases[P[0]] = [1]
requires = {}
for i, p in enumerate(P):
    nxt = P[i + 1] if i + 1 < n else None
    requires[p] = {v: (() if nxt is None else ((nxt, (1, 2) if v == 1 else (2, None)),))
                   for v in range(1, nv + 1)}
deployments = {"d1": {"criticality": 5, "windows": frozenset(range(7)), "frozen": False,
                      "packages": {p: 1 for p in P}}}
advisories = {"A1": {"package": P[-1], "ranges": [(None, 2)], "severity": 95, "likelihood": 900,
                     "published_day": 0, "exploited_day": 0}}
exposures = [{"deployment_id": "d1", "advisory_id": "A1", "package": P[-1], "opened_day": 0,
              "fix_by": 7}]
t = time.monotonic()
out = planner.make_plan(1, slots, deployments, advisories, exposures, releases, requires)
print(f"N={n} V={nv} slots={slots} policy={os.environ.get('PLANNER_POLICY', 'improved')}: "
      f"{len(out)} upgrades in {time.monotonic() - t:.3f} s")

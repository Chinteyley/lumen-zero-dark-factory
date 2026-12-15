"""Plan time on the edges of the spec §2 data volume (L026), for both policies.

The cases are the builder's review cases. Releases are capped at 3,000 in total but not per
package, so they may bunch into a few packages. Each case calls the policies directly with
slots=1000, checks that the inputs are not mutated, and checks that the improved plan does not
depend on the order of the exposures.

    python stage-1/tools/stress_planner.py
"""
from __future__ import annotations

import copy
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import planner  # noqa: E402  pylint: disable=wrong-import-position

# name, (packages, releases per package, advisories, deployments, packages per deployment,
#        ranges per advisory)
CASES = [
    ("uniform max (100x30 rel, 600 adv x1)", (100, 30, 600, 300, 30, 1)),
    ("uniform max, 10 ranges", (100, 30, 600, 300, 30, 10)),
    ("skewed: 10 pkgs x 300 rel, 600 adv x3", (10, 300, 600, 300, 10, 3)),
    ("one pkg: 3000 rel, 600 adv x1", (1, 3000, 600, 300, 1, 1)),
    ("one pkg: 3000 rel, 600 adv x10", (1, 3000, 600, 300, 1, 10)),
]


def build(npkg, nrel, nadv, ndep, pkgs_per_dep, nranges, seed=1):  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    """A planner input of the given shape (the builder's construction)."""
    rng = random.Random(seed)
    names = [f"p{i:03}" for i in range(npkg)]
    releases = {p: [(1, 0, k) for k in range(nrel)] for p in names}
    advisories = {}
    for i in range(nadv):
        p = names[i % npkg]
        rs = []
        for _ in range(nranges):
            a = rng.randrange(nrel - 1)
            b = rng.randrange(a + 1, nrel)
            rs.append(((1, 0, a), (1, 0, b)))
        advisories[f"A{i:04}"] = {"package": p, "ranges": rs, "severity": rng.randint(0, 100),
                                  "likelihood": 10, "published_day": 0, "exploited_day": None}
    deployments, exposures = {}, []
    for d in range(ndep):
        pk = {p: (1, 0, rng.randrange(nrel // 4)) for p in rng.sample(names, pkgs_per_dep)}
        deployments[f"d{d:03}"] = {"criticality": 3, "windows": frozenset(range(7)),
                                   "packages": pk}
    for d, row in deployments.items():
        for a, adv in advisories.items():
            v = row["packages"].get(adv["package"])
            if v is not None and planner.inside(v, adv["ranges"]):
                exposures.append({"deployment_id": d, "advisory_id": a,
                                  "package": adv["package"], "opened_day": 0, "fix_by": 30})
    return deployments, advisories, exposures, releases


def main() -> int:
    worst = 0.0
    for name, args in CASES:
        state = build(*args)
        snap = copy.deepcopy(state)
        print(f"-- {name}: {len(state[2])} open exposures")
        for policy in ("starting", "improved"):
            fn = planner.starting_policy if policy == "starting" else planner.improved_policy
            started = time.perf_counter()
            out = fn(0, 1000, *state)
            took = time.perf_counter() - started
            worst = max(worst, took)
            print(f"   {policy:9s} {took * 1000:8.1f} ms  upgrades={len(out)}")
        assert snap == state, "inputs mutated"
        deployments, advisories, exposures, releases = state
        assert planner.improved_policy(0, 1000, deployments, advisories,
                                       list(reversed(exposures)), releases) == \
            planner.improved_policy(0, 1000, *state), "depends on exposure order"
    print(f"worst {worst * 1000:.1f} ms")
    return 0 if worst < 0.2 else 1


if __name__ == "__main__":
    sys.exit(main())

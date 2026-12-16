"""White-box review tool for the planner seam (not part of the black-box suite).

  python planner_inputs_check.py <stage-1 dir> [--steps N] [--seeds a-b] [--policy P]

Drives app.state.State in process through random writes and, before every plan, checks:
  1. the cached planner views equal views built from scratch (the pre-cache code);
  2. make_plan does not mutate any input (deep copy compared after the call);
  3. make_plan gives the same plan for a shuffled exposure list (order independence);
  4. the plan the State records equals the plan from a from-scratch input build.
"""
from __future__ import annotations

import argparse
import copy
import os
import random
import sys


def fresh_inputs(state):
    """The planner inputs as the pre-cache core built them (fresh copies, sorted)."""
    deployments = {d: {"criticality": row["criticality"], "windows": row["windows"],
                       "packages": dict(row["packages"])}
                   for d, row in state.deployments.items()}
    advisories = {a: {"package": row["package"], "ranges": list(row["parsed"]),
                      "severity": row["severity"], "likelihood": row["likelihood"],
                      "published_day": row["published_day"],
                      "exploited_day": row["exploited_day"]}
                  for a, row in state.advisories.items()}
    exposures = [{"deployment_id": d, "advisory_id": a,
                  "package": state.advisories[a]["package"],
                  "opened_day": e["opened_day"], "fix_by": e["fix_by"]}
                 for (d, a), e in sorted(state.exposures.items())]
    releases = {p: list(v) for p, v in state.releases.items()}
    return deployments, advisories, exposures, releases


def run(stage1, seed, steps):
    sys.path.insert(0, stage1)
    from app import planner                      # noqa: E402  pylint: disable=import-outside-toplevel
    from app.state import State, Refusal         # noqa: E402  pylint: disable=import-outside-toplevel
    rng = random.Random(seed)
    deps = [{"deployment_id": f"d{i}", "team_id": "t", "criticality": rng.randint(1, 5),
             "windows": rng.sample(range(7), rng.randint(1, 4))} for i in range(12)]
    state = State({"teams": [{"team_id": "t", "token": "x"}], "deployments": deps,
                   "feed_token": "f", "scanner_token": "s", "ops_token": "o"})
    pkgs = ["a", "b", "c"]
    vers = [f"{i // 4}.{i % 4}.0" for i in range(16)]
    released = {p: [] for p in pkgs}
    n_adv = plans = 0
    day = 0
    for step in range(steps):
        day += rng.random() < 0.4
        kind = rng.random()
        try:
            if kind < 0.2:
                p, v = rng.choice(pkgs), rng.choice(vers)
                state.release({"package": p, "version": v, "day": day})
                released[p].append(v)
            elif kind < 0.32:
                n_adv += 1
                lo = rng.randrange(0, 12)
                hi = rng.randrange(lo + 1, 16)
                ranges = [{"introduced": None if rng.random() < .2 else vers[lo],
                           "fixed": None if rng.random() < .2 else vers[hi]}]
                state.advisory({"advisory_id": f"A{n_adv}", "package": rng.choice(pkgs),
                                "ranges": ranges, "severity": rng.choice([10, 50, 75, 95]),
                                "likelihood": 1, "day": day})
            elif kind < 0.38 and n_adv:
                state.exploited(f"A{rng.randint(1, n_adv)}", {"day": day})
            elif kind < 0.45:
                body = {"day": day}
                if rng.random() < .5:
                    body["criticality"] = rng.randint(1, 5)
                else:
                    body["windows"] = rng.sample(range(7), rng.randint(1, 3))
                state.change(rng.choice(deps)["deployment_id"], body)
            elif kind < 0.8:
                run_now = [{"package": p, "version": rng.choice(released[p])}
                           for p in rng.sample(pkgs, rng.randint(0, 3)) if released[p]]
                state.scan(rng.choice(deps)["deployment_id"], {"day": day,
                                                                "packages": run_now})
            else:
                inputs = state.planner_inputs()
                ref = fresh_inputs(state)
                d_c, a_c, e_c, r_c = inputs
                assert d_c == ref[0], f"seed {seed} step {step}: deployment views stale"
                assert a_c == ref[1], f"seed {seed} step {step}: advisory views stale"
                key = lambda e: (e["deployment_id"], e["advisory_id"])   # noqa: E731
                assert sorted(e_c, key=key) == ref[2], f"seed {seed} step {step}: exposures"
                assert r_c == ref[3], f"seed {seed} step {step}: release views stale"
                slots = rng.choice([0, 1, 2, 5, 50])
                before = copy.deepcopy(inputs)
                got = planner.make_plan(day, slots, *inputs)
                assert inputs == before, f"seed {seed} step {step}: planner mutated inputs"
                shuffled = list(e_c)
                rng.shuffle(shuffled)
                assert planner.make_plan(day, slots, d_c, a_c, shuffled, r_c) == got, \
                    f"seed {seed} step {step}: plan depends on exposure order"
                assert planner.make_plan(day, slots, *ref) == got, \
                    f"seed {seed} step {step}: cached and fresh inputs plan differently"
                if day not in state.plans:
                    status, answer = state.plan({"day": day, "slots": slots})
                    assert status == 201
                    want = [{"deployment_id": d, "package": p,
                             "version": f"{v[0]}.{v[1]}.{v[2]}"} for d, p, v in got]
                    assert answer["plan"]["upgrades"] == want
                plans += 1
        except Refusal:
            pass
    return plans


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage1")
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--seeds", default="1-40")
    ap.add_argument("--policy", default=None, help="sets PLANNER_POLICY before import")
    args = ap.parse_args()
    if args.policy:
        os.environ["PLANNER_POLICY"] = args.policy
    lo, _, hi = args.seeds.partition("-")
    total = 0
    for seed in range(int(lo), int(hi or lo) + 1):
        total += run(os.path.abspath(args.stage1), seed, args.steps)
    print(f"ok: {total} plans checked (views == fresh, inputs unmutated, "
          f"order-independent, recorded plan == fresh plan)")


if __name__ == "__main__":
    main()

"""White-box review tool for the Stage 3 planner (not part of the black-box suite).

  python planner_fuzz_s3.py <stage-3 dir> [--trials N] [--seed S]

Generates small random instances in the D36 input format, calls `make_plan` for both
policies and checks the result by brute force, independently of the planner's own code:
  - rule 3 (L003-L007, L250-L252, L265, L275, L420-L422) on the combined upgrades;
  - rule 4 as replaced (L423): when slots remain, no assignment of newer versions to any subset
    of one eligible deployment's not-yet-upgraded packages, valid together with the plan and
    within slots, closes an open exposure (exhaustive enumeration);
  - the starting policy (L470-L475) against a reference that restarts the walk after every
    addition ("restart" reading) and one that finishes the walk first ("finish" reading); sets
    are compared when the smallest closing set is unique, else only their size.
"""
from __future__ import annotations

import argparse
import itertools
import os
import random
import sys


MAX_DEPLOYMENTS = 3
SHARED_ONLY = False


def gen(rng):
    names = ["a", "b", "c", "d", "e"][: rng.randint(2, 5)]
    pk = {n: (rng.choice(["plain", "wren"]), n) for n in names}
    # requirements stay in one ecosystem: give everything the same ecosystem half the time
    if SHARED_ONLY or rng.random() < 0.5:
        eco = "wren" if SHARED_ONLY else rng.choice(["plain", "wren"])
        pk = {n: (eco, n) for n in names}
    pkgs = list(pk.values())
    released = {p: sorted(rng.sample(range(1, 6), rng.randint(1, 4))) for p in pkgs}
    yanked = {p: {v for v in vs if rng.random() < 0.15} for p, vs in released.items()}
    releases = {p: [v for v in vs if v not in yanked[p]] for p, vs in released.items()}

    def rnd_range():
        lo = rng.choice([None, 1, 2, 3, 4])
        hi = rng.choice([None, 2, 3, 4, 5, 6])
        if lo is not None and hi is not None and lo >= hi:
            hi = None
        return lo, hi

    requires = {}
    for p, vs in released.items():
        same = [q for q in pkgs if q != p and q[0] == p[0]]
        for v in vs:
            if same and rng.random() < 0.6:
                reqs = tuple((q, rnd_range()) for q in rng.sample(same, rng.randint(1, len(same))))
            else:
                reqs = ()
            requires.setdefault(p, {})[v] = reqs
    deployments = {}
    for i in range(rng.randint(1, MAX_DEPLOYMENTS)):
        run = {p: rng.choice(released[p][:max(1, len(released[p]) - 1)])
               for p in pkgs if rng.random() < 0.85}
        deployments[f"d{i}"] = {"criticality": rng.randint(1, 5),
                                "windows": frozenset(range(7)) if rng.random() < 0.85
                                else frozenset({3}),
                                "frozen": rng.random() < 0.1, "packages": run}
    advisories, exposures = {}, []
    for j in range(rng.randint(1, 4)):
        p = rng.choice(pkgs)
        ranges = [rnd_range() for _ in range(rng.randint(1, 2))]
        running = [d["packages"][p] for d in deployments.values() if p in d["packages"]]
        if running and rng.random() < 0.8:      # cover a running version, fixed above it
            v = rng.choice(running)
            ranges[0] = (rng.choice([None, v]), v + rng.randint(1, 3))
        aid = f"A{j}"
        advisories[aid] = {"package": p, "ranges": ranges, "severity": rng.choice([10, 50, 95]),
                           "likelihood": 100, "published_day": 0,
                           "exploited_day": rng.choice([None, 0])}
        for did, d in deployments.items():
            v = d["packages"].get(p)
            if v is not None and inside(v, ranges):
                exposures.append({"deployment_id": did, "advisory_id": aid, "package": p,
                                  "opened_day": 0, "fix_by": rng.choice([0, 30])})
    exposures.sort(key=lambda e: (e["deployment_id"], e["advisory_id"]))
    return {"day": 1, "slots": rng.randint(0, 6), "deployments": deployments,
            "advisories": advisories, "exposures": exposures, "releases": releases,
            "requires": requires}


def inside(v, ranges):
    return any((lo is None or v >= lo) and (hi is None or v < hi) for lo, hi in ranges)


def holds(v, rng_):
    return v is not None and inside(v, [rng_])


def eligible(inst, did):
    d = inst["deployments"][did]
    return inst["day"] % 7 in d["windows"] and not d["frozen"]


def cost(ups):
    slots = set()
    for i, (did, p, v) in enumerate(ups):
        slots.add(("plain", i) if p[0] == "plain" else (p, v))
    return len(slots)


def broken(inst, did, ups):
    d = inst["deployments"][did]
    run = dict(d["packages"])
    moved = set()
    for u_did, p, v in ups:
        if u_did == did:
            run[p] = v
            moved.add(p)
    for p, v in run.items():
        for q, r in inst["requires"].get(p, {}).get(v, ()):
            if (p in moved or q in moved) and not holds(run.get(q), r):
                return (p, v, q, r, run.get(q))
    return None


def rule3(inst, ups):
    """None when `ups` satisfy rule 3, else the reason."""
    if cost(ups) > inst["slots"]:
        return f"slots {cost(ups)} > {inst['slots']}"
    seen = set()
    for did, p, v in ups:
        d = inst["deployments"].get(did)
        if d is None or not eligible(inst, did):
            return f"{did} not eligible"
        if p not in d["packages"]:
            return f"{did} does not run {p}"
        if v not in inst["releases"].get(p, ()):
            return f"{p} {v} not released or yanked"
        if not v > d["packages"][p]:
            return f"{p} {v} not newer"
        if (did, p) in seen:
            return f"two upgrades of {did} {p}"
        seen.add((did, p))
    for did in {u[0] for u in ups}:
        b = broken(inst, did, ups)
        if b:
            return f"{did}: {b}"
    return None


def open_on(inst, did):
    return [e for e in inst["exposures"] if e["deployment_id"] == did]


def closes(inst, did, extra):
    moved = {p: v for _, p, v in extra}
    for e in open_on(inst, did):
        p = e["package"]
        if p in moved and not inside(moved[p], inst["advisories"][e["advisory_id"]]["ranges"]):
            return e["advisory_id"]
    return None


def all_sets(inst, did, ups):
    """Every non-empty set of upgrades of `did` on packages not yet upgraded in `ups`."""
    d = inst["deployments"][did]
    done = {p for u_did, p, _ in ups if u_did == did}
    choices = []
    for p, v in sorted(d["packages"].items()):
        if p in done:
            continue
        choices.append([None] + [(did, p, w) for w in inst["releases"].get(p, ()) if w > v])
    for combo in itertools.product(*choices):
        extra = [c for c in combo if c is not None]
        if extra:
            yield extra


def rule4(inst, ups):
    if cost(ups) >= inst["slots"]:
        return None
    for did in sorted(inst["deployments"]):
        if not eligible(inst, did) or not open_on(inst, did):
            continue
        for extra in all_sets(inst, did, ups):
            if closes(inst, did, extra) and rule3(inst, ups + extra) is None:
                return f"{did}: {extra} closes {closes(inst, did, extra)} with " \
                       f"{cost(ups)} < {inst['slots']} slots"
    return None


def ranked(inst):
    rows = []
    for e in inst["exposures"]:
        did, aid, p = e["deployment_id"], e["advisory_id"], e["package"]
        if not eligible(inst, did):
            continue
        d, a = inst["deployments"][did], inst["advisories"][e["advisory_id"]]
        run = d["packages"][p]
        if not any(v > run and not inside(v, a["ranges"]) for v in inst["releases"].get(p, ())):
            continue
        w = d["criticality"] * a["severity"]
        if a["exploited_day"] is not None and a["exploited_day"] <= inst["day"]:
            w *= 10
        if inst["day"] > e["fix_by"]:
            w *= 5
        rows.append((-w, did, aid, p))
    return sorted(rows)


def starting_reference(inst, reading):
    """L470-L475. Returns (plan, ambiguous) where ambiguous marks a tie between smallest sets."""
    ups, ambiguous = [], False
    rows = ranked(inst)

    def single(did, aid, p):
        run = inst["deployments"][did]["packages"][p]
        for v in inst["releases"].get(p, ()):
            if v > run and not inside(v, inst["advisories"][aid]["ranges"]):
                if rule3(inst, ups + [(did, p, v)]) is None:
                    return (did, p, v)
        return None

    while True:
        added = False
        for _, did, aid, p in rows:
            if any(u[0] == did and u[1] == p for u in ups):
                continue
            up = single(did, aid, p)
            if up:
                ups.append(up)
                added = True
                if reading == "restart":
                    break
        if added:
            continue
        for _, did, aid, p in rows:
            if any(u[0] == did and u[1] == p for u in ups):
                continue
            ranges = inst["advisories"][aid]["ranges"]
            good = [extra for extra in all_sets(inst, did, ups)
                    if any(q == p and not inside(v, ranges) for _, q, v in extra)
                    and rule3(inst, ups + extra) is None]
            if good:
                least = min(len(x) for x in good)
                smallest = [x for x in good if len(x) == least]
                if len(smallest) > 1:
                    ambiguous = True
                ups.extend(smallest[0])
                break
        else:
            return ups, ambiguous


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage3")
    ap.add_argument("--trials", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--deployments", type=int, default=3, help="most deployments per instance")
    ap.add_argument("--shared-only", action="store_true", help="every package in wren")
    args = ap.parse_args()
    global MAX_DEPLOYMENTS, SHARED_ONLY  # pylint: disable=global-statement
    MAX_DEPLOYMENTS, SHARED_ONLY = args.deployments, args.shared_only
    sys.path.insert(0, os.path.abspath(args.stage3))
    from app import planner  # pylint: disable=import-outside-toplevel
    extra = {"extend_calls": 0, "extend_moves": 0}
    if hasattr(planner, "extend_shared"):     # white-box: count moves the S3-E extension adds
        original = planner.extend_shared

        def counted(day, deployments, advisories, plan):
            before = len(plan.output)
            original(day, deployments, advisories, plan)
            extra["extend_calls"] += 1
            extra["extend_moves"] += len(plan.output) - before
        planner.extend_shared = counted

    rng = random.Random(args.seed)
    stats = {"plans": 0, "nonempty": 0, "multi": 0, "rule": 0, "start_exact": 0, "start_size_only": 0,
             "start_restart_only": 0, "start_finish_only": 0, "start_mismatch": 0}
    failures = []
    for trial in range(args.trials):
        inst = gen(rng)
        for policy in ("improved", "starting"):
            if policy == "starting":
                os.environ["PLANNER_POLICY"] = "starting"
            else:
                os.environ.pop("PLANNER_POLICY", None)
            ups = planner.make_plan(inst["day"], inst["slots"], inst["deployments"],
                                    inst["advisories"], inst["exposures"], inst["releases"],
                                    inst["requires"])
            ups = [tuple(u) for u in ups]
            stats["plans"] += 1
            stats["nonempty"] += bool(ups)
            stats["multi"] += any(sum(u[0] == d for u in ups) > 1 for d in inst["deployments"])
            problem = rule3(inst, ups) or rule4(inst, ups)
            if problem:
                stats["rule"] += 1
                failures.append((trial, policy, problem, inst, ups))
                continue
            if policy == "starting":
                a, amb_a = starting_reference(inst, "restart")
                b, amb_b = starting_reference(inst, "finish")
                got = sorted(ups)
                if got == sorted(a) and got == sorted(b):
                    stats["start_exact"] += 1
                elif got == sorted(a):
                    stats["start_restart_only"] += 1
                elif got == sorted(b):
                    stats["start_finish_only"] += 1
                elif (amb_a or amb_b) and len(got) in (len(a), len(b)):
                    stats["start_size_only"] += 1
                else:
                    stats["start_mismatch"] += 1
                    failures.append((trial, policy, f"starting: got {got}, restart {sorted(a)}, "
                                     f"finish {sorted(b)}", inst, ups))
    os.environ.pop("PLANNER_POLICY", None)
    print({**stats, **extra})
    for trial, policy, problem, inst, ups in failures[:5]:
        print(f"--- trial {trial} {policy}: {problem}\n  plan {ups}\n  instance {inst}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

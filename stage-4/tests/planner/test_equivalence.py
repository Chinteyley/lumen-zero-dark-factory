"""The optimised policies of app/planner.py give exactly the plans of the brute-force reference
(tests/planner/reference_planner.py) on random states, and finish within 200 ms on the edges of
the spec §2 data volume (the builder's stress cases, tools/stress_planner.py)."""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[1] / "tools"))
sys.path.insert(0, str(HERE))

import reference_planner as reference  # noqa: E402  pylint: disable=wrong-import-position
import stress_planner  # noqa: E402  pylint: disable=wrong-import-position
from test_planner import check_rules  # noqa: E402  pylint: disable=wrong-import-position
from app import planner  # noqa: E402  pylint: disable=wrong-import-position


def random_state(rng: random.Random):  # pylint: disable=too-many-locals
    """A random planner input: few or many packages, releases with gaps and shared endpoints,
    advisories with 1-10 possibly overlapping ranges and null bounds, exploited or not."""
    npkg = rng.choice((1, 2, 5, 12))
    names = [(rng.choice(("plain", "wren", "crane", "heron")), f"p{i}") for i in range(npkg)]
    releases = {}
    for name in names:
        pool = {(rng.randint(0, 2), rng.randint(0, 6), rng.randint(0, 6))
                for _ in range(rng.choice((1, 3, 10, 40)))}
        releases[name] = sorted(pool)
    universe = {name: sorted(set(releases[name]) |
                             {(rng.randint(0, 3), rng.randint(0, 7), rng.randint(0, 7))
                              for _ in range(5)}) for name in names}
    advisories = {}
    for i in range(rng.choice((1, 4, 15, 60))):
        name = rng.choice(names)
        ranges = []
        for _ in range(rng.choice((1, 1, 2, 3, 10))):
            a, b = sorted(rng.sample(universe[name], 2)) if len(universe[name]) > 1 \
                else (universe[name][0], None)
            kind = rng.random()
            ranges.append((None if kind < 0.15 else a, None if 0.15 <= kind < 0.3 else b))
        advisories[f"A{i:03}"] = {"package": name, "ranges": ranges,
                                  "severity": rng.choice((rng.randint(0, 100), 95, 75, 50)),
                                  "likelihood": rng.randint(0, 1000),
                                  "published_day": 0,
                                  "exploited_day": rng.choice((None, None, 2, 30))}
    deployments = {}
    for i in range(rng.choice((1, 5, 30))):
        packages = {}
        for name in names:
            if releases[name] and rng.random() < 0.7:
                packages[name] = rng.choice(releases[name])
        deployments[f"d{i:02}"] = {"criticality": rng.randint(1, 5),
                                   "windows": frozenset(rng.sample(range(7), rng.randint(1, 7))),
                                   "packages": packages, "frozen": rng.random() < .1}
    exposures = []
    for did, d in deployments.items():
        for aid, a in advisories.items():
            running = d["packages"].get(a["package"])
            if running is not None and planner.inside(running, a["ranges"]):
                opened = rng.randrange(40)
                exposures.append({"deployment_id": did, "advisory_id": aid,
                                  "package": a["package"], "opened_day": opened,
                                  "fix_by": opened + rng.choice((7, 30, 90, 180))})
    return deployments, advisories, exposures, releases


@pytest.mark.parametrize("seed", range(300))
def test_identical_plans_to_the_reference_on_random_states(seed):
    rng = random.Random(seed)
    state = random_state(rng)
    for day in (rng.randrange(60), rng.randrange(60)):
        for slots in (1, 3, 1000):
            assert planner.improved_policy(day, slots, *state) == \
                reference.improved_policy(day, slots, *state), (day, slots)
            assert planner.starting_policy(day, slots, *state) == \
                reference.starting_policy(day, slots, *state), (day, slots)


@pytest.mark.parametrize("seed", range(300))
@pytest.mark.parametrize("policy", ["starting", "improved"])
def test_rules_3_and_4_hold_on_random_states(seed, policy):
    """Property: on random states both policies keep rules 3 and 4 (one upgrade per
    deployment+package, window days only, released newer versions only, at most `slots`, and
    the fill to `slots` while any closing upgrade remains)."""
    rng = random.Random(10_000 + seed)
    state = random_state(rng)
    fn = planner.starting_policy if policy == "starting" else planner.improved_policy
    for day in (rng.randrange(60), rng.randrange(60)):
        for slots in (1, 2, 5, 1000):
            check_rules(day, slots, *state, fn(day, slots, *state))


def test_oldest_outside_matches_a_walk():
    rng = random.Random(7)
    for _ in range(3000):
        versions = sorted({(0, rng.randint(0, 9), rng.randint(0, 9)) for _ in range(12)})
        running = rng.choice(versions)
        ranges = []
        for _ in range(rng.randint(1, 4)):
            a, b = sorted(rng.sample(versions, 2)) if len(versions) > 1 else (versions[0], None)
            ranges.append((None if rng.random() < 0.2 else a, None if rng.random() < 0.2 else b))
        walk = next((v for v in versions if v > running and not planner.inside(v, ranges)),
                    None)
        assert planner.oldest_outside(versions, running, ranges) == walk


@pytest.mark.parametrize("case", stress_planner.CASES, ids=[c[0] for c in stress_planner.CASES])
@pytest.mark.parametrize("policy", ["starting", "improved"])
def test_stress_cases_plan_within_200_ms(case, policy):
    name, args = case
    state = stress_planner.build(*args)
    fn = planner.starting_policy if policy == "starting" else planner.improved_policy
    took = min(_timed(fn, state) for _ in range(2))
    assert took < 0.2, f"{name} {policy}: {took * 1000:.0f} ms"


def _timed(fn, state):
    started = time.perf_counter()
    fn(0, 1000, *state)
    return time.perf_counter() - started

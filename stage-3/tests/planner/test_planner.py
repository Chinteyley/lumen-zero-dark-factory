"""Unit tests of app/planner.py: the starting policy of spec §14, rules 3 and 4 of spec §1, and
the make_plan contract (pure, deterministic, policy switch)."""
from __future__ import annotations

import copy
import os
import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app import planner  # noqa: E402  pylint: disable=wrong-import-position

POLICIES = [planner.starting_policy, planner.improved_policy]


def v(text):
    return tuple(int(x) for x in text.split("."))


def dep(criticality=3, windows=range(7), **packages):
    return {"criticality": criticality, "windows": frozenset(windows),
            "packages": {("plain", p): v(x) for p, x in packages.items()}}


def adv(package, ranges, severity=50, exploited_day=None, likelihood=10, published_day=0):
    return {"package": ("plain", package),
            "ranges": [(None if a is None else v(a), None if b is None else v(b))
                       for a, b in ranges],
            "severity": severity, "likelihood": likelihood, "published_day": published_day,
            "exploited_day": exploited_day}


def exp(deployment_id, advisory_id, package, opened_day=0, fix_by=90):
    return {"deployment_id": deployment_id, "advisory_id": advisory_id, "package": ("plain", package),
            "opened_day": opened_day, "fix_by": fix_by}


def rels(**packages):
    return {("plain", p): sorted(v(x) for x in xs) for p, xs in packages.items()}


# --- a reference check of rules 3 and 4, written from spec §1 and §10 alone ------------------

def check_rules(day, slots, deployments, advisories, exposures, releases, plan):
    done = set()
    used = sum(p[0] == "plain" for d, p, v in plan) + len(
        {(p, v) for d, p, v in plan if p[0] != "plain"})
    assert used <= slots
    for deployment_id, package, target in plan:
        d = deployments[deployment_id]
        assert not d.get("frozen") and day % 7 in d["windows"], "rule 3: outside windows"
        assert package in d["packages"], "rule 3: package not run"
        assert target in releases.get(package, ()), "rule 3: not released"
        assert target > d["packages"][package], "rule 3: not newer"
        assert (deployment_id, package) not in done, "rule 3: twice"
        done.add((deployment_id, package))
    if used < slots:
        for e in exposures:
            d = deployments[e["deployment_id"]]
            if d.get("frozen") or day % 7 not in d["windows"] or (e["deployment_id"], e["package"]) in done:
                continue
            running = d["packages"][e["package"]]
            ranges = advisories[e["advisory_id"]]["ranges"]
            closers = [r for r in releases.get(e["package"], ())
                       if r > running and not planner.inside(r, ranges)]
            assert not closers, f"rule 4: {e} could still be closed"


# --- the starting policy -----------------------------------------------------------------

def test_ranks_by_weight_then_deployment_then_advisory():
    deployments = {"d2": dep(criticality=2, a="1.0.0"), "d1": dep(criticality=2, a="1.0.0"),
                   "d3": dep(criticality=5, a="1.0.0")}
    advisories = {"B": adv("a", [(None, "2.0.0")], severity=50),
                  "A": adv("a", [(None, "2.0.0")], severity=50)}
    exposures = [exp(d, a, "a") for d in ("d1", "d2", "d3") for a in ("A", "B")]
    releases = rels(a=["1.0.0", "2.0.0"])
    plan = planner.starting_policy(0, 2, deployments, advisories, exposures, releases)
    # d3 has the highest weight; then d1 and d2 tie on weight and d1 is lower.
    assert plan == [("d3", ("plain", "a"), v("2.0.0")), ("d1", ("plain", "a"), v("2.0.0"))]


def test_tie_on_deployment_breaks_by_advisory_id_and_picks_its_target():
    # Same deployment, same weight: the lower advisory_id decides the target version.
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A2": adv("a", [(None, "1.1.0")]), "A1": adv("a", [(None, "1.2.0")])}
    exposures = [exp("d1", "A2", "a"), exp("d1", "A1", "a")]
    releases = rels(a=["1.0.0", "1.1.0", "1.2.0"])
    plan = planner.starting_policy(0, 5, deployments, advisories, exposures, releases)
    assert plan == [("d1", ("plain", "a"), v("1.2.0"))]


def test_ids_compare_as_strings():
    deployments = {"d10": dep(a="1.0.0"), "d9": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")])}
    exposures = [exp("d9", "A", "a"), exp("d10", "A", "a")]
    releases = rels(a=["1.0.0", "2.0.0"])
    plan = planner.starting_policy(0, 1, deployments, advisories, exposures, releases)
    assert plan == [("d10", ("plain", "a"), v("2.0.0"))]       # "d10" < "d9" character by character


def test_target_is_oldest_newer_release_outside_every_range_of_that_advisory():
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A": adv("a", [("1.0.0", "1.2.0"), ("1.3.0", "1.5.0")])}
    releases = rels(a=["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "2.0.0", "0.9.0"])
    plan = planner.starting_policy(0, 3, deployments, advisories, [exp("d1", "A", "a")],
                                   releases)
    assert plan == [("d1", ("plain", "a"), v("1.2.0"))]


def test_versions_compare_as_numbers():
    deployments = {"d1": dep(a="1.9.0")}
    advisories = {"A": adv("a", [(None, "1.10.0")])}
    releases = rels(a=["1.9.0", "1.10.0", "1.9.5"])
    plan = planner.starting_policy(0, 3, deployments, advisories, [exp("d1", "A", "a")],
                                   releases)
    assert plan == [("d1", ("plain", "a"), v("1.10.0"))]


def test_one_upgrade_per_deployment_and_package():
    deployments = {"d1": dep(a="1.0.0", b="1.0.0")}
    advisories = {"A1": adv("a", [(None, "1.1.0")], severity=90),
                  "A2": adv("a", [(None, "1.2.0")], severity=80),
                  "B1": adv("b", [(None, "1.1.0")], severity=10)}
    exposures = [exp("d1", "A1", "a"), exp("d1", "A2", "a"), exp("d1", "B1", "b")]
    releases = rels(a=["1.0.0", "1.1.0", "1.2.0"], b=["1.0.0", "1.1.0"])
    plan = planner.starting_policy(0, 10, deployments, advisories, exposures, releases)
    assert plan == [("d1", ("plain", "a"), v("1.1.0")), ("d1", ("plain", "b"), v("1.1.0"))]
    check_rules(0, 10, deployments, advisories, exposures, releases, plan)


@pytest.mark.parametrize("policy", POLICIES)
def test_windows(policy):
    deployments = {"d1": dep(windows=[0, 3], a="1.0.0"), "d2": dep(windows=[1], a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")])}
    exposures = [exp("d1", "A", "a"), exp("d2", "A", "a")]
    releases = rels(a=["1.0.0", "2.0.0"])
    assert policy(10, 5, deployments, advisories, exposures, releases) == \
        [("d1", ("plain", "a"), v("2.0.0"))]                     # 10 mod 7 == 3
    assert policy(8, 5, deployments, advisories, exposures, releases) == \
        [("d2", ("plain", "a"), v("2.0.0"))]                     # 8 mod 7 == 1
    assert policy(12, 5, deployments, advisories, exposures, releases) == []


@pytest.mark.parametrize("policy", [None, "starting"])
def test_slots_zero(monkeypatch, policy):
    if policy:
        monkeypatch.setenv("PLANNER_POLICY", policy)
    else:
        monkeypatch.delenv("PLANNER_POLICY", raising=False)
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")])}
    assert planner.make_plan(0, 0, deployments, advisories, [exp("d1", "A", "a")],
                             rels(a=["1.0.0", "2.0.0"])) == []


@pytest.mark.parametrize("policy", POLICIES)
def test_fixed_null_advisory_has_no_closer_and_is_not_listed(policy):
    deployments = {"d1": dep(a="1.0.0", b="1.0.0")}
    advisories = {"A": adv("a", [("1.0.0", None)], severity=100, exploited_day=0),
                  "B": adv("b", [(None, "1.1.0")], severity=1)}
    exposures = [exp("d1", "A", "a"), exp("d1", "B", "b")]
    releases = rels(a=["1.0.0", "1.5.0", "3.0.0"], b=["1.0.0", "1.1.0"])
    plan = policy(0, 1, deployments, advisories, exposures, releases)
    assert plan == [("d1", ("plain", "b"), v("1.1.0"))]
    check_rules(0, 1, deployments, advisories, exposures, releases, plan)


@pytest.mark.parametrize("policy", POLICIES)
def test_no_newer_release_no_upgrade(policy):
    deployments = {"d1": dep(a="2.0.0")}
    advisories = {"A": adv("a", [(None, "3.0.0")])}
    releases = rels(a=["1.0.0", "2.0.0"])
    assert policy(0, 5, deployments, advisories, [exp("d1", "A", "a")], releases) == []


def test_weight_factors_order_the_plan():
    deployments = {"d1": dep(criticality=1, a="1.0.0"), "d2": dep(criticality=1, a="1.0.0"),
                   "d3": dep(criticality=1, a="1.0.0"), "d4": dep(criticality=4, a="1.0.0")}
    advisories = {"P": adv("a", [(None, "2.0.0")], severity=50),
                  "X": adv("a", [(None, "2.0.0")], severity=50, exploited_day=5),
                  "F": adv("a", [(None, "2.0.0")], severity=50, exploited_day=11)}
    exposures = [exp("d1", "P", "a", fix_by=9),       # overdue on day 10: 1*50*5 = 250
                 exp("d2", "X", "a", fix_by=90),      # exploited: 1*50*10 = 500
                 exp("d3", "F", "a", fix_by=90),      # exploited only from day 11: 50
                 exp("d4", "P", "a", fix_by=10)]      # not overdue on its fix_by day: 200
    releases = rels(a=["1.0.0", "2.0.0"])
    plan = planner.starting_policy(10, 4, deployments, advisories, exposures, releases)
    assert [p[0] for p in plan] == ["d2", "d1", "d4", "d3"]


@pytest.mark.parametrize("policy", POLICIES)
def test_rule4_fill(policy):
    # Six closable deployment+package pairs, plenty of slots: every one is planned.
    deployments = {f"d{i}": dep(a="1.0.0", b="1.0.0") for i in range(3)}
    advisories = {"A": adv("a", [(None, "1.1.0")]), "B": adv("b", [(None, "1.1.0")])}
    exposures = [exp(f"d{i}", x, x.lower()) for i in range(3) for x in ("A", "B")]
    releases = rels(a=["1.0.0", "1.1.0"], b=["1.0.0", "1.1.0"])
    plan = policy(0, 100, deployments, advisories, exposures, releases)
    assert len(plan) == 6
    check_rules(0, 100, deployments, advisories, exposures, releases, plan)
    plan = policy(0, 4, deployments, advisories, exposures, releases)
    assert len(plan) == 4
    check_rules(0, 4, deployments, advisories, exposures, releases, plan)


# --- the make_plan contract, on random fleets ------------------------------------------------

def random_world(seed, deployments=300, packages=100, advisories=600, per_deployment=30):
    rng = random.Random(seed)
    names = [("plain", f"p{i:03}") for i in range(packages)]
    releases = {}
    for name in names:
        out, cur = [], (1, 0, 0)
        for _ in range(30):
            out.append(cur)
            cur = rng.choice([(cur[0], cur[1], cur[2] + 1), (cur[0], cur[1] + 1, 0),
                              (cur[0] + 1, 0, 0)])
        releases[name] = sorted(out)
    advs = {}
    for i in range(advisories):
        name = rng.choice(names)
        rs = releases[name]
        a = rng.randrange(len(rs) - 1)
        b = rng.randrange(a + 1, len(rs))
        fixed = None if rng.random() < 0.1 else rs[b]
        advs[f"A{i:04}"] = {"package": name, "ranges": [(rs[a] if rng.random() < .9 else None,
                                                         fixed)],
                            "severity": rng.randint(0, 100), "likelihood": rng.randint(0, 1000),
                            "published_day": 0,
                            "exploited_day": rng.choice([None, None, None, 3, 50])}
    deps = {}
    for i in range(deployments):
        chosen = rng.sample(names, per_deployment)
        deps[f"d{i:03}"] = {"criticality": rng.randint(1, 5),
                            "windows": frozenset(rng.sample(range(7), rng.randint(1, 7))),
                            "packages": {p: rng.choice(releases[p]) for p in chosen}}
    by_package = {}
    for aid, a in advs.items():
        by_package.setdefault(a["package"], []).append(aid)
    exposures = []
    for did, d in deps.items():
        for p, running in d["packages"].items():
            for aid in by_package.get(p, ()):
                if planner.inside(running, advs[aid]["ranges"]):
                    opened = rng.randrange(40)
                    exposures.append({"deployment_id": did, "advisory_id": aid, "package": p,
                                      "opened_day": opened, "fix_by": opened + 30})
    exposures.sort(key=lambda e: (e["deployment_id"], e["advisory_id"]))
    return deps, advs, exposures, releases


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("policy", POLICIES)
def test_random_fleets_keep_rules_3_and_4(seed, policy):
    world = random_world(seed, deployments=60, packages=20, advisories=120, per_deployment=10)
    for day in range(seed, seed + 7):
        for slots in (0, 1, 7, 36, 1000):
            plan = policy(day, slots, *world) if slots else []
            check_rules(day, slots, *world, plan)


@pytest.mark.parametrize("policy", ["starting", "default"])
def test_pure_deterministic_and_fast_at_full_volume(monkeypatch, policy):
    monkeypatch.setenv("PLANNER_POLICY", policy)
    world = random_world(42)
    frozen = copy.deepcopy(world)
    started = time.perf_counter()
    first = planner.make_plan(45, 1000, *world)
    took = time.perf_counter() - started
    assert world == frozen, "inputs mutated"
    shuffled = (world[0], world[1], list(reversed(world[2])), world[3])
    assert planner.make_plan(45, 1000, *shuffled) == first, "depends on input order"
    check_rules(45, 1000, *world, first)
    assert took < 0.2, f"{took:.3f} s at full volume"


def test_policy_switch(monkeypatch):
    calls = []
    monkeypatch.setattr(planner, "starting_policy", lambda *a: calls.append("s") or [])
    monkeypatch.setattr(planner, "improved_policy", lambda *a: calls.append("i") or [])
    monkeypatch.setenv("PLANNER_POLICY", "starting")
    planner.make_plan(0, 1, {}, {}, [], {})
    monkeypatch.setenv("PLANNER_POLICY", "anything")
    planner.make_plan(0, 1, {}, {}, [], {})
    monkeypatch.delenv("PLANNER_POLICY")
    planner.make_plan(0, 1, {}, {}, [], {})
    assert calls == ["s", "i", "i"]
    assert "PLANNER_POLICY" not in os.environ


# --- the improved policy ---------------------------------------------------------------------

def test_improved_targets_the_release_that_closes_most_weight():
    # The starting policy closes only A1 (oldest outside A1's range); 1.3.0 closes A1, A2, A3.
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A1": adv("a", [(None, "1.1.0")], severity=60),
                  "A2": adv("a", [(None, "1.2.0")], severity=50),
                  "A3": adv("a", [(None, "1.3.0")], severity=40)}
    exposures = [exp("d1", a, "a") for a in ("A1", "A2", "A3")]
    releases = rels(a=["1.0.0", "1.1.0", "1.2.0", "1.3.0"])
    assert planner.starting_policy(0, 1, deployments, advisories, exposures, releases) == \
        [("d1", ("plain", "a"), v("1.1.0"))]
    assert planner.improved_policy(0, 1, deployments, advisories, exposures, releases) == \
        [("d1", ("plain", "a"), v("1.3.0"))]


def test_improved_avoids_a_target_that_opens_a_worse_exposure():
    # 2.0.0 closes A but lies inside B (severity 100); 1.5.0 closes A and opens nothing.
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "1.5.0")], severity=50),
                  "B": adv("a", [("2.0.0", None)], severity=100)}
    releases = rels(a=["1.0.0", "1.5.0", "2.0.0"])
    assert planner.improved_policy(0, 1, deployments, advisories, [exp("d1", "A", "a")],
                                   releases) == [("d1", ("plain", "a"), v("1.5.0"))]


def test_improved_prefers_the_newest_of_equally_good_targets():
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "1.1.0")])}
    releases = rels(a=["1.0.0", "1.1.0", "1.2.0", "1.4.0"])
    assert planner.improved_policy(0, 1, deployments, advisories, [exp("d1", "A", "a")],
                                   releases) == [("d1", ("plain", "a"), v("1.4.0"))]


def test_improved_ranks_pairs_by_total_weight_removed():
    # d1/a carries two medium exposures (2 * 3 * 50 = 300); d2/a one larger (5 * 50 = 250).
    deployments = {"d1": dep(criticality=3, a="1.0.0"), "d2": dep(criticality=5, a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")], severity=50),
                  "B": adv("a", [(None, "2.0.0")], severity=50)}
    exposures = [exp("d1", "A", "a"), exp("d1", "B", "a"), exp("d2", "A", "a")]
    releases = rels(a=["1.0.0", "2.0.0"])
    assert planner.improved_policy(0, 1, deployments, advisories, exposures, releases) == \
        [("d1", ("plain", "a"), v("2.0.0"))]


def test_improved_credits_an_imminent_fix_by():
    # Same weight today; d2's exposure turns overdue tomorrow, d1's in 60 days.
    deployments = {"d1": dep(a="1.0.0"), "d2": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")], severity=50)}
    exposures = [exp("d1", "A", "a", fix_by=70), exp("d2", "A", "a", fix_by=10)]
    releases = rels(a=["1.0.0", "2.0.0"])
    assert planner.improved_policy(10, 1, deployments, advisories, exposures, releases) == \
        [("d2", ("plain", "a"), v("2.0.0"))]


def test_improved_still_fills_with_a_negative_value_pair():
    # The only closer of A opens a worse B; with a slot free, rule 4 still requires it.
    deployments = {"d1": dep(a="1.0.0")}
    advisories = {"A": adv("a", [(None, "2.0.0")], severity=10),
                  "B": adv("a", [("2.0.0", None)], severity=100)}
    releases = rels(a=["1.0.0", "2.0.0"])
    plan = planner.improved_policy(0, 3, deployments, advisories, [exp("d1", "A", "a")],
                                   releases)
    assert plan == [("d1", ("plain", "a"), v("2.0.0"))]
    check_rules(0, 3, deployments, advisories, [exp("d1", "A", "a")], releases, plan)


def test_credit_counts_overdue_days_in_the_horizon():
    # severity 10, not exploited, horizon 7 from day 10, fix_by 12: days 13..16 overdue.
    assert planner.credit(10, 0, None, 12, 10, 7) == 10 * 1000 * (1 + 2 + 5 * 4)
    assert planner.credit(10, 0, 3, 5, 10, 1) == 10 * 1000 * 10 * 5

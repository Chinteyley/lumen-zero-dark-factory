"""L420–426, L470–475. A small exhaustive oracle also checks re-walks and minimality."""
import itertools
import random

import pytest

from app import planner

LIB, API, WORKER, OTHER = [("plain", name) for name in ("libz", "api", "worker", "other")]
POLICIES = (planner.starting_policy, planner.improved_policy)


def inputs(running, vulnerable):
    deployments = {d: {"packages": pkgs, "windows": {0}, "criticality": 1}
                   for d, pkgs in running.items()}
    advisories = {}
    exposures = []
    for i, (p, fixed) in enumerate(vulnerable):
        aid = f"a{i:02}"
        advisories[aid] = {"package": p, "ranges": [(None, fixed)], "severity": 99 - i,
                           "likelihood": 0, "exploited_day": None}
        for did, packages in running.items():
            if p in packages and packages[p] < fixed:
                exposures.append({"deployment_id": did, "package": p, "advisory_id": aid,
                                  "fix_by": 7, "opened_day": 0})
    return deployments, advisories, exposures


@pytest.mark.parametrize("policy", POLICIES)
def test_two_clients(policy):
    state = inputs({"d": {LIB: 10, API: 10, WORKER: 10, OTHER: 10}}, [(LIB, 11)])
    releases = {LIB: [10, 11, 20], API: [10, 20], WORKER: [10, 20]}
    requires = {API: {10: [(LIB, (None, 11))], 20: [(LIB, (11, None))]},
                WORKER: {10: [(LIB, (None, 11))], 20: [(LIB, (11, 20))]},
                OTHER: {10: [(("plain", "missing"), (10, None))]}}
    assert policy(0, 2, *state, releases, requires) == []
    assert sorted(policy(0, 3, *state, releases, requires)) == sorted(
        [("d", LIB, 11), ("d", API, 20), ("d", WORKER, 20)])
    # Yanked client target blocks the entire bundle. Its yanked current
    # release still imposes its upper bound on the library.
    releases[WORKER] = []
    assert policy(0, 3, *state, releases, requires) == []


@pytest.mark.parametrize("policy", POLICIES)
def test_cycles_and_missing_dependency(policy):
    state = inputs({"d": {LIB: 1, API: 1}}, [(LIB, 2)])
    releases = {LIB: [2, 3], API: [2, 3], OTHER: [1]}
    requires = {LIB: {2: [(API, (2, 3))], 3: [(OTHER, (None, None))]},
                API: {2: [(LIB, (2, 3))]}}
    assert policy(0, 2, *state, releases, requires) == [("d", LIB, 2), ("d", API, 2)]
    requires[API][2] = [(LIB, (3, None))]
    assert policy(0, 2, *state, releases, requires) == []


@pytest.mark.parametrize("policy", POLICIES)
def test_partial_and_fully_shared_sets(policy):
    p, q = ("wren", "p"), ("wren", "q")
    state = inputs({"a": {p: 1}, "b": {p: 1, q: 1}, "c": {p: 1, q: 1},
                    "d": {p: 1, q: 1}, "e": {p: 1}}, [(p, 2)])
    state[0]["d"]["frozen"] = True
    state[0]["e"]["windows"] = {1}
    releases = {p: [2], q: [2]}
    requires = {q: {1: [(p, (None, 2))], 2: [(p, (2, None))]}}
    assert policy(0, 1, *state, releases, requires) == [("a", p, 2)]
    assert sorted(policy(0, 2, *state, releases, requires)) == sorted(
        [("a", p, 2), ("b", p, 2), ("b", q, 2), ("c", p, 2), ("c", q, 2)])


def test_restart_and_paid_version_after_full():
    p, q, r = [("wren", name) for name in ("p", "q", "r")]
    state = inputs({"a": {p: 1, q: 1, r: 1}, "b": {p: 1}}, [(p, 2), (q, 2), (r, 2)])
    state[0]["a"]["criticality"] = 5
    # q unblocks p. Restarting immediately picks p ahead of r, leaving a
    # shared version that b may use even though its own oldest closer is 2.
    releases = {p: [2, 3], q: [2], r: [2]}
    requires = {q: {1: [(p, (None, 2))]}, p: {2: [(r, (2, None))]}}
    assert planner.starting_policy(0, 2, *state, releases, requires) == [
        ("a", q, 2), ("a", p, 3), ("b", p, 3)]


def test_minimum_precedes_version_tie_break():
    state = inputs({"d": {LIB: 1, API: 1, WORKER: 1}}, [(LIB, 2)])
    releases = {LIB: [2, 3, 4], API: [2, 3], WORKER: [2]}
    requires = {LIB: {2: [(API, (2, None)), (WORKER, (2, None))],
                      3: [(API, (2, None))], 4: [(WORKER, (2, None))]}}
    assert planner.starting_policy(0, 3, *state, releases, requires) == [
        ("d", LIB, 3), ("d", API, 2)]


def legal(running, moves, capacity, needs):
    paid = {(d if p[0] == "plain" else "", p, v) for (d, p), v in moves.items()}
    if len(paid) > capacity:
        return False
    for d, pkgs in running.items():
        for p, old in pkgs.items():
            for q, (lo, hi) in needs.get(p, {}).get(moves.get((d, p), old), ()):
                if (d, p) in moves or (d, q) in moves:
                    v = moves.get((d, q), pkgs.get(q))
                    if v is None or (lo is not None and v < lo) or (hi is not None and v >= hi):
                        return False
    return True


def candidates(d, p, running, moves, capacity, needs, releases):
    remaining = [q for q in running[d] if (d, q) not in moves]
    choices = [[v for v in releases[q] if v > running[d][q]] + [None] for q in remaining]
    for targets in itertools.product(*choices):
        extra = {(d, q): v for q, v in zip(remaining, targets) if v is not None}
        if (d, p) in extra and legal(running, {**moves, **extra}, capacity, needs):
            yield extra


@pytest.mark.parametrize("seed", range(250))
def test_exhaustive_small_deployment(seed):
    rng = random.Random(seed)
    ecosystem = rng.choice(("plain", "heron"))
    packages = [(ecosystem, str(i)) for i in range(4)]
    running = {d: {p: 1 for p in packages if rng.random() < 0.9} for d in ("a", "b")}
    releases = {p: [v for v in (2, 3) if rng.random() < 0.85] for p in packages}
    needs = {p: {v: [(q, rng.choice([(None, 2), (2, 3), (3, None), (2, None)]))
                     for q in packages if p != q and rng.random() < 0.33]
                 for v in (1, 2, 3)} for p in packages}
    slots = rng.randint(1, 6)
    state = inputs(running, [(p, 2) for p in packages[:3]])
    ranked = [(d, p) for p in packages[:3] for d in running if p in running[d]]
    for policy in POLICIES:
        plan = policy(0, slots, *state, releases, needs)
        chosen = {(d, p): v for d, p, v in plan}
        assert len(chosen) == len(plan)
        assert all(p in running[d] and v in releases[p] for d, p, v in plan)
        assert legal(running, chosen, slots, needs)
        for d, p in ranked:
            if (d, p) not in chosen:
                assert not list(candidates(d, p, running, chosen, slots, needs, releases))
        if policy is planner.starting_policy:
            # Every prefix must take a single if possible, otherwise the
            # shortest set for the first feasible exposure in the ranking.
            prefix = {}
            while len(prefix) < len(plan):
                options = [(len(group), rank, group[d, p], group)
                           for rank, (d, p) in enumerate(ranked) if (d, p) not in prefix
                           for group in candidates(d, p, running, prefix, slots, needs, releases)]
                key = lambda row: (row[0] > 1, row[1], row[0], row[2])
                best = min(options, key=key)
                added = {(d, p): v for d, p, v in plan[len(prefix):len(prefix) + best[0]]}
                assert any(key(o) == key(best) and o[3] == added for o in options)
                prefix.update(added)


@pytest.mark.parametrize("policy", POLICIES)
def test_blocked_fanout_does_not_enumerate_the_obsolete_clients(policy):
    """Every client needs to change, but the last has no released successor."""
    from time import perf_counter

    clients = [("plain", f"client{i}") for i in range(7)]
    releases = {p: list(range(1, 6)) for p in clients}
    releases[LIB] = [1, 2]
    releases[clients[-1]] = [1]
    needs = {p: {1: ((LIB, (None, 2)),)} for p in clients}
    running = {str(i): dict.fromkeys(releases, 1) for i in range(300)}
    state = inputs(running, [(LIB, 2)])
    started = perf_counter()
    assert policy(0, 1000, *state, releases, needs) == []
    assert perf_counter() - started < 0.2


def test_paid_companion_must_be_considered_even_with_equivalent_older_release():
    p, q = ("wren", "p"), ("wren", "q")
    state = inputs({"a": {p: 2, q: 1}, "b": {p: 1, q: 1}}, [(p, 2), (q, 3)])
    needs = {q: {1: [(p, (None, 2))], 2: [(p, (2, None))], 3: [(p, (2, None))]}}
    assert planner.starting_policy(0, 2, *state, {p: [2], q: [2, 3]}, needs) == [
        ("a", q, 3), ("b", p, 2), ("b", q, 3)]


@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("length,versions,count", [(5, 30, 1), (12, 5, 1), (30, 100, 300)])
def test_chain_one_slot_short_and_exact_fit(policy, length, versions, count):
    """Every old client blocks moving its dependency until the client also moves."""
    from time import perf_counter

    packages = [("wren", f"p{i:02d}") for i in range(length)]
    releases = {p: list(range(1, versions + 1)) for p in packages}
    needs = {p: {v: ((q, (1, 2) if v == 1 else (2, None)),) for v in releases[p]}
             for p, q in zip(packages, packages[1:])}
    running = {str(i): dict.fromkeys(packages, 1) for i in range(count)}
    state = inputs(running, [(packages[-1], 2)])
    for capacity in (length - 1, length):
        start = perf_counter()
        plan = policy(0, capacity, *state, releases, needs)
        elapsed = perf_counter() - start
        if capacity < length:
            assert plan == []
        else:
            assert len(plan) == length * count
            assert all(v >= 2 for _, _, v in plan)
            assert legal(running, {(d, p): v for d, p, v in plan}, capacity, needs)
        assert elapsed < 0.8, f"{policy.__name__} took {elapsed:.3f}s with {capacity} slots"

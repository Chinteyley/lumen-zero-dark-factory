"""Randomised stage-3 quarters against the stage-3 model: releases with random requirements
(cycles and broken requirements included), scans, advisories, flags, changes, freezes, yanks
and daily plans. Every day the exposures (with `via`), summary and deployments must match the
model and every plan must pass rules 3 and 4 as stage 3 has them; at the end every `as_of`
day is compared (L408-L426, L430-L441)."""
from __future__ import annotations

import random

import pytest

import helpers as h
from helpers import ok
from model3 import Model3

VERSIONS = {"wren": ["1.0.0", "1.1.0", "2.0.0-rc.1", "2.0.0", "3.0.0"],
            "plain": ["1.0.0", "1.1.0", "2.0.0", "3.0.0"]}
NAMES = {"wren": ["api", "core", "libz", "util", "web"], "plain": ["libz", "tool", "zz"]}
DEPS = [f"d{i}" for i in range(1, 7)]


def fleet(rng):
    return {"teams": [{"team_id": "t1", "token": h.T1}, {"team_id": "t2", "token": h.T2}],
            "deployments": [{"deployment_id": d, "team_id": "t1" if i % 2 else "t2",
                             "criticality": rng.randint(1, 5),
                             "windows": sorted(rng.sample(range(7), rng.randint(2, 7)))}
                            for i, d in enumerate(DEPS)],
            "feed_token": h.FEED, "scanner_token": h.SCANNER, "ops_token": h.OPS}


def rand_range(rng, eco):
    vs = VERSIONS[eco]
    i = rng.randrange(-1, len(vs))
    j = rng.randrange(i + 1, len(vs) + 1)
    return {"introduced": vs[i] if i >= 0 else None, "fixed": vs[j] if j < len(vs) else None}


def rand_requires(rng, eco, name):
    others = [n for n in NAMES[eco] if n != name]
    if rng.random() < 0.4:
        return []
    return [{"package": n, "range": rand_range(rng, eco)}
            for n in rng.sample(others, rng.randint(1, min(3, len(others))))]


@pytest.mark.parametrize("seed", range(6))
def test_random_quarter_against_model(seed):
    rng = random.Random(9000 + seed)
    body = fleet(rng)
    w = h.World(body)
    m = Model3(body)
    try:
        pending = {(e, n): list(VERSIONS[e]) for e in NAMES for n in NAMES[e]}
        for key in pending:
            rng.shuffle(pending[key])
        adv_n = 0

        def release_some(day, count):
            for _ in range(count):
                left = [k for k, vs in pending.items() if vs]
                if not left:
                    return
                eco, name = rng.choice(left)
                v = pending[(eco, name)].pop()
                reqs = rand_requires(rng, eco, name)
                r = ok(w.release(name, v, day, eco=eco, requires=reqs), 201)
                assert r["release"]["requires"] == reqs, "L407"
                m.release((eco, name), v, day, reqs)

        release_some(0, 20)
        for day in range(0, 22):
            release_some(day, rng.randint(0, 2))
            if rng.random() < 0.6:
                adv_n += 1
                eco = rng.choice(list(NAMES))
                name = rng.choice(NAMES[eco])
                ranges = [rand_range(rng, eco) for _ in range(rng.randint(1, 2))]
                sev = rng.choice([10, 45, 75, 95])
                ok(w.advise(f"A{adv_n}", package=name, ranges=ranges, severity=sev, eco=eco,
                            day=day), 201)
                m.advise(f"A{adv_n}", (eco, name), ranges, sev, day)
            for dep in rng.sample(DEPS, rng.randint(0, 3)):
                run = {}
                for eco in NAMES:
                    for name in NAMES[eco]:
                        rel = m.releases.get((eco, name))
                        if rel and rng.random() < 0.6:
                            run[(eco, name)] = rng.choice(rel)
                ok(w.scan(dep, day, run))
                m.scan(dep, run, day)
            if m.advisories and rng.random() < 0.2:
                a = rng.choice(sorted(m.advisories))
                if m.advisories[a]["exploited_day"] is None:
                    ok(w.flag(a, day))
                    m.flag(a, day)
            if rng.random() < 0.15:
                dep = rng.choice(DEPS)
                crit = rng.randint(1, 5)
                ok(w.change(dep, day, criticality=crit))
                m.change(dep, day, criticality=crit)
            if rng.random() < 0.1:
                dep = rng.choice(DEPS)
                until = day + rng.randint(0, 2)
                ok(w.freeze(dep, day, until, day), 201)
                m.freeze(dep, day, until, day)
            if rng.random() < 0.1:
                keys = [k for k, rel in m.releases.items() if rel]
                eco, name = rng.choice(keys)
                text = rng.choice(m.releases[(eco, name)])
                if not m.is_yanked((eco, name), text):
                    ok(w.yank(name, text, day, eco=eco))
                    m.yank((eco, name), text, day)
            slots = rng.randint(0, 6)
            plan = ok(w.plan(day, slots), 201)["plan"]
            m.accept(day)
            m.check_plan(plan, day, slots)
            # teams carry out some of the plan the same day (a later scan, L001)
            for dep, run in m.carry_out(plan, day).items():
                if rng.random() < 0.7:
                    ok(w.scan(dep, day, run))
                    m.scan(dep, run, day)
            assert w.exposures() == m.exposures(), f"L411-L415 seed {seed} day {day}"
            assert w.summary() == m.summary(), f"day {day}"
            for dep in DEPS:
                assert w.deployment(dep) == m.deployment(dep)
        for d in range(m.day + 1):
            v = m.at(d)
            assert w.exposures(as_of=d) == v.exposures(), f"L434 seed {seed} as_of {d}"
            assert w.summary(as_of=d) == v.summary(), f"L437 seed {seed} as_of {d}"
            for dep in DEPS:
                assert w.deployment(dep, as_of=d) == v.deployment(dep), f"L440 {dep} {d}"
    finally:
        w.close()

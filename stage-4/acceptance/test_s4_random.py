"""Randomised stage-4 quarters against the independent stage-4 model (model4.py): stage-3
traffic (releases with requirements, scans, advisories, changes, freezes, yanks, daily
plans) plus late scans up to 14 days back, amendments, withdrawals, late exploit flags with
`since`, acceptances by ops and teams, and upgrades teams fail to carry out. Every day the
present reads and advisories must match the model and each plan must pass rules 3 and 4
(accepted exposures left out of rule 4); at the end every `as_of` and every (known, as_of)
read is compared (L500-L570, L575)."""
from __future__ import annotations

import os
import random

import pytest

import helpers as h
from helpers import ok
from s4 import S4

VERSIONS = {"wren": ["1.0.0", "1.1.0", "2.0.0-rc.1", "2.0.0", "3.0.0"],
            "plain": ["1.0.0", "1.1.0", "2.0.0", "3.0.0"]}
NAMES = {"wren": ["api", "core", "libz"], "plain": ["libz", "tool"]}
DEPS = [f"d{i}" for i in range(1, 7)]
SEEDS = int(os.environ.get("S4_RANDOM_SEEDS", "6"))
DAYS = int(os.environ.get("S4_RANDOM_DAYS", "24"))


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
    if rng.random() < 0.5:
        return []
    return [{"package": n, "range": rand_range(rng, eco)}
            for n in rng.sample(others, rng.randint(1, len(others)))]


@pytest.mark.parametrize("seed", range(SEEDS))
def test_random_stage4_quarter_against_model(seed):                     # L500-L575
    rng = random.Random(14000 + seed)
    body = fleet(rng)
    w = h.World(body)
    b = S4(w, body)
    m = b.m
    try:
        pending = {(e, n): list(VERSIONS[e]) for e in NAMES for n in NAMES[e]}
        for key in pending:
            rng.shuffle(pending[key])
        released: dict[tuple, list] = {}
        adv_n = 0

        def release_some(day, count):
            for _ in range(count):
                left = [k for k, vs in pending.items() if vs]
                if not left:
                    return
                eco, name = rng.choice(left)
                v = pending[(eco, name)].pop()
                b.rel(name, v, day, eco=eco, requires=rand_requires(rng, eco, name))
                released.setdefault((eco, name), []).append((v, day))

        def random_running(upto):
            """Versions released by day `upto` (a late scan reports what ran then)."""
            run = {}
            for key, vs in released.items():
                vs = [v for v, d in vs if d <= upto]
                if vs and rng.random() < 0.6:
                    run[key] = rng.choice(vs)
            return run

        def live_advs():
            return [a for a in b.advs if m.advisory(a)["withdrawn_day"] is None]

        release_some(0, 14)
        for day in range(DAYS):
            release_some(day, rng.randint(0, 1))
            if rng.random() < 0.5:
                adv_n += 1
                eco = rng.choice(list(NAMES))
                name = rng.choice(NAMES[eco])
                b.adv(f"A{adv_n}", name, ranges=[rand_range(rng, eco)
                                                 for _ in range(rng.randint(1, 2))],
                      severity=rng.choice([10, 45, 75, 95]), day=day, eco=eco)
            for dep in rng.sample(DEPS, rng.randint(0, 3)):
                b.scan(dep, random_running(day), day)
            # late scans (L540-L545)
            for dep in rng.sample(DEPS, rng.randint(0, 2)):
                late = rng.randint(max(0, day - 14), day)
                b.scan(dep, random_running(late), late)
            live = live_advs()
            if live and rng.random() < 0.3:                       # L500-L503
                a = rng.choice(live)
                eco = m.advisory(a)["ecosystem"]
                kw = {}
                if rng.random() < 0.6:
                    kw["ranges"] = [rand_range(rng, eco) for _ in range(rng.randint(1, 2))]
                if not kw or rng.random() < 0.5:
                    kw["severity"] = rng.choice([5, 40, 70, 90, 100])
                b.amend(a, day, **kw)
            live = live_advs()
            if live and rng.random() < 0.08:                      # L504, L505
                b.withdraw(rng.choice(live), day)
            live = [a for a in live_advs() if m.advisory(a)["exploited_day"] is None]
            if live and rng.random() < 0.25:                      # L520-L525
                a = rng.choice(live)
                pub = m.advisory(a)["published_day"]
                since = None if rng.random() < 0.3 else rng.randint(pub, day)
                b.flag(a, day, since)
            if rng.random() < 0.15:
                dep = rng.choice(DEPS)
                b.change(dep, day, criticality=rng.randint(1, 5))
            if rng.random() < 0.08:
                dep = rng.choice(DEPS)
                b.freeze(dep, day, day + rng.randint(0, 2), day)
            exposed = sorted(m.state().open)
            for dep, adv in rng.sample(exposed, min(len(exposed), rng.randint(0, 2))):
                team = m.team[dep]                                 # L560-L566
                caller = b.client(team) if rng.random() < 0.5 else None
                b.accept(dep, adv, day + rng.randint(0, 8), day, caller=caller)
            slots = rng.randint(0, 5)
            plan = b.plan(day, slots)                              # rules 3, 4 (L568)
            for dep, run in m.carry_out(plan).items():             # L575: some fail
                if rng.random() < 0.7:
                    b.scan(dep, run, day)
            b.compare_now(where=f"seed {seed} day {day}")
        top = m.highest
        known = sorted({top} | set(rng.sample(range(top), min(top, 6))))
        b.compare_all(ecos=("plain", "wren"), known_days=known, where=f"seed {seed}")
    finally:
        w.close()

"""Randomized stage-2 worlds against the model: four ecosystems, versions written several
ways, yanks and freezes, plans carried out (L002, L005, L139, L164, L204-L215, L250-L275).
With ACCEPT_STARTING=1 every plan must equal the starting policy exactly (L310-L313)."""
from __future__ import annotations

import os
import random

import httpx
import pytest

import helpers as h
import versions as V
from helpers import err, ok
from model import Model

STARTING = os.environ.get("ACCEPT_STARTING") == "1"
POOL = {
    "plain": ["1.0.0", "1.5.0", "2.0.0", "2.1.0", "3.0.0", "1.10.0"],
    "wren": ["1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0-beta", "1.1.0-beta.2", "1.1.0",
             "2.0.0+b1", "1.1.0-1"],
    "heron": ["1.0", "1.0.post1", "1.1a1", "1.1", "2.0.dev0", "2.0", "1!0.1", "1.1rc2"],
    "crane": ["1.0~rc1", "1.0", "1.0-1", "1.0+dfsg1-1", "1.1", "2.0~rc1-1", "2:0.1", "1.0a"],
}
PACKAGES = [("plain", "libz"), ("wren", "libz"), ("heron", "libq"), ("crane", "libq"),
            ("heron", "libz"), ("crane", "liba")]


def spelled(eco, v, rng):
    """Another text of the same version (or v itself)."""
    if rng.random() < 0.6:
        return v
    if eco == "wren":
        alt = (v.split("+")[0]) + f"+s{rng.randint(1, 9)}"
    elif eco == "heron":
        alt = v if "!" in v else ("0!" + v if rng.random() < 0.5 else None)
        if alt is None:
            head = v
            for suf in (".post", ".dev", "rc", "a", "b"):
                if suf in v:
                    i = v.index(suf)
                    head = v[:i] + ".0" + v[i:]
                    break
            else:
                head = v + ".0"
            alt = head
    elif eco == "crane":
        alt = v if ":" in v else "0:" + v
        if "-" not in alt and rng.random() < 0.5:
            alt += "-0"
    else:
        alt = v
    assert V.same(eco, v, alt), (eco, v, alt)
    return alt


def random_world(rng):
    deps = []
    for i in range(rng.randint(5, 9)):
        deps.append({"deployment_id": f"r{rng.choice(['', '0', '1'])}{i}",
                     "team_id": rng.choice(["ta", "tb"]), "criticality": rng.randint(1, 5),
                     "windows": rng.sample(range(7), rng.randint(1, 5))})
    return {"teams": [{"team_id": "ta", "token": "ta-t"}, {"team_id": "tb", "token": "tb-t"}],
            "deployments": deps, "feed_token": h.FEED, "scanner_token": h.SCANNER,
            "ops_token": h.OPS}


def rand_range(eco, rng):
    vs = sorted(POOL[eco] + {"plain": ["0.5.0"], "wren": ["0.5.0"], "heron": ["0.5"],
                              "crane": ["0.5"]}[eco], key=lambda v: V.key(eco, v))
    for _ in range(20):
        lo = None if rng.random() < 0.2 else rng.choice(vs)
        hi = None if rng.random() < 0.2 else rng.choice(vs)
        if lo is None or hi is None or V.older(eco, lo, hi):
            return {"introduced": lo if lo is None else spelled(eco, lo, rng),
                    "fixed": hi if hi is None else spelled(eco, hi, rng)}
    return {"introduced": None, "fixed": None}


def export():
    r = httpx.get(f"{h.BASE_URL}/_test/export", timeout=h.TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r.json()


@pytest.mark.parametrize("seed", [11, 12, 13, 14, 15, 16])
def test_randomized_stage2_against_model(seed):
    play(seed)


@pytest.mark.parametrize("seed", [17, 18])
def test_randomized_stage2_with_import_midway(seed):                # L183, L283
    play(seed, interrupt="import")


@pytest.mark.restart
@pytest.mark.parametrize("seed", [19])
def test_randomized_stage2_with_restart_midway(seed, needs_restart):  # L029, L176
    play(seed, interrupt="restart")


def play(seed, interrupt=None, days=28):
    rng = random.Random(seed)
    body = random_world(rng)
    w = h.World(body)
    m = Model(body)
    teams = {"ta": w.client("ta-t"), "tb": w.client("tb-t")}
    adv_n = 0
    try:
        for day in range(days):
            for _ in range(rng.randint(0, 3)):                          # releases
                p = rng.choice(PACKAGES)
                v = spelled(p[0], rng.choice(POOL[p[0]]), rng)
                r = w.release(p[1], v, day, eco=p[0])
                if m.released_text(p, v) is not None:
                    err(r, 409, "already_released")
                else:
                    assert ok(r, 201)["release"] == {"ecosystem": p[0], "package": p[1],
                                                     "version": v, "day": day,
                                                     "requires": []}  # S3: L407
                    m.release(p, v, day)
            if rng.random() < 0.4:                                     # advisories
                adv_n += 1
                aid = f"ADV-{adv_n:02d}"
                p = rng.choice(PACKAGES)
                ranges = [rand_range(p[0], rng) for _ in range(rng.randint(1, 2))]
                sev = rng.choice([0, 20, 39, 40, 69, 70, 89, 90, 100])
                ok(w.advise(aid, package=p[1], ranges=ranges, severity=sev, day=day,
                            eco=p[0]), 201)
                m.advise(aid, p, ranges, sev, day)
            if adv_n and rng.random() < 0.2:                           # exploited
                aid = f"ADV-{rng.randint(1, adv_n):02d}"
                r = w.flag(aid, day)
                if m.advisories[aid]["exploited_day"] is None:
                    ok(r); m.flag(aid, day)
                else:
                    err(r, 409, "already_exploited")
            if rng.random() < 0.35:                                    # yanks
                p = rng.choice(PACKAGES)
                v = spelled(p[0], rng.choice(POOL[p[0]]), rng)
                r = w.yank(p[1], v, day, eco=p[0])
                text = m.released_text(p, v)
                if text is None:
                    err(r, 409, "unknown_release")
                elif m.is_yanked(p, v):
                    err(r, 409, "already_yanked")
                else:
                    assert ok(r)["yank"] == {"ecosystem": p[0], "package": p[1],
                                             "version": text, "day": day}
                    m.yank(p, v, day)
            if rng.random() < 0.3:                                     # freezes
                dep = rng.choice(list(m.deps))
                frm = day + rng.randint(0, 3)
                until = frm + rng.randint(0, 3)
                caller = w.ops if rng.random() < 0.5 else teams[m.deps[dep]["team"]]
                ok(w.freeze(dep, frm, until, day, caller=caller), 201)
                m.freeze(dep, frm, until, day)
            if rng.random() < 0.15:                                    # changes
                dep = rng.choice(list(m.deps))
                kw = {}
                if rng.random() < 0.6:
                    kw["criticality"] = rng.randint(1, 5)
                if not kw or rng.random() < 0.5:
                    kw["windows"] = rng.sample(range(7), rng.randint(1, 4))
                got = ok(w.change(dep, day, **kw))["deployment"]
                m.change(dep, day, **kw)
                assert got == m.deployment(dep)
            for dep in rng.sample(list(m.deps), rng.randint(0, 3)):    # own deploys
                running = {}
                for p in rng.sample(PACKAGES, rng.randint(0, 4)):
                    if m.releases.get(p):
                        running[p] = spelled(p[0], rng.choice(m.releases[p]), rng)
                got = ok(w.scan(dep, day, running))["deployment"]
                m.scan(dep, running, day)
                assert got == m.deployment(dep)
            slots = rng.choice([0, 1, 1, 2, 3, 5, 50])                 # plan, carry out
            plan = ok(w.plan(day, slots), 201)["plan"]
            m.check_plan(plan, day, slots)
            if STARTING:
                want = m.starting_plan(day, slots)
                assert plan["upgrades"] == want, f"day {day} starting policy:\n got " \
                                                 f"{plan['upgrades']}\nwant {want}"
            m.accept(day)
            for dep, running in m.carry_out(plan, day).items():
                ok(w.scan(dep, day, running))
                m.scan(dep, running, day)
            assert w.exposures() == m.exposures(), f"day {day}"
            assert w.summary() == m.summary(), f"day {day}"
            eco = rng.choice(V.ECOSYSTEMS)
            assert w.exposures(ecosystem=eco) == m.exposures(ecosystem=eco), f"day {day} {eco}"
            if day % 5 == 0:
                for t, c in teams.items():
                    assert w.exposures(c) == m.exposures(team=t)
                for dep in m.deps:
                    assert w.deployment(dep) == m.deployment(dep)
            if day == 14 and interrupt == "import":
                doc = export()
                ok(h.reset(h.STANDARD), 204)
                r = httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)
                assert r.status_code == 204, h.describe(r)
            elif day == 14 and interrupt == "restart":
                h.restart_service()
    finally:
        w.close()

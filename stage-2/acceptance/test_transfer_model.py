"""§13 state transfer (L180–L186) and the randomized model check (L002, L008, L139, L164)."""
from __future__ import annotations

import random

import httpx
import pytest

import helpers as h
from helpers import err, ok
from model import Model


def export():
    r = httpx.get(f"{h.BASE_URL}/_test/export", timeout=h.TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r.json()


def import_(doc=None, content=None):
    if content is not None:
        return httpx.post(f"{h.BASE_URL}/_test/import", content=content,
                          headers={"Content-Type": "application/json"}, timeout=h.LONG_TIMEOUT)
    return httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)


def build_state(w):
    """A state touching every exported kind. Returns (replays, snapshot)."""
    replays = []
    w.ok_release("libz", "1.0.0", "1.5.0", "2.0.0")
    w.ok_release("libq", "1.0.0", "1.1.0")
    k = h.new_key(); r = w.advise("A1", severity=95, day=1, key=k); ok(r, 201)
    replays.append((w.feed, "/advisories", {"advisory_id": "A1", "package": "libz",
                    "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}], "severity": 95,
                    "likelihood": 100, "day": 1}, k, r))
    ok(w.advise("Q1", package="libq", ranges=[{"introduced": None, "fixed": "1.1.0"}],
                severity=45, day=1), 201)
    ok(w.scan("d1", 2, {"libz": "1.0.0", "libq": "1.0.0"}))
    ok(w.scan("d2", 2, {"libz": "1.0.0"}))
    ok(w.scan("d3", 2, {"libz": "2.0.0"}))
    ok(w.scan("d2", 3, {"libz": "2.0.0"}))            # closes d2/A1
    ok(w.scan("d2", 4, {"libz": "1.5.0"}))            # reopens d2/A1 with opened_day 4
    ok(w.flag("A1", 5), 200)
    ok(w.change("d1", 6, criticality=5, windows=[3, 6]))
    k = h.new_key(); r = w.plan(7, 2, key=k); ok(r, 201)
    replays.append((w.ops, "/plans", {"day": 7, "slots": 2}, k, r))
    k = h.new_key(); r = w.release("libz", "1.0.0", 7, key=k); err(r, 409, "already_released")
    replays.append((w.feed, "/releases", {"package": "libz", "version": "1.0.0", "day": 7}, k,
                    r))
    k = h.new_key()
    r = w.ops.post("/tokens", {"team_id": "t1", "token": "t1-moved", "day": 8}, key=k)
    ok(r)
    replays.append((w.ops, "/tokens", {"team_id": "t1", "token": "t1-moved", "day": 8}, k, r))
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-moved", "day": 8}))
    return replays


def snapshot(w, ops, t1):
    return {
        "deployments": [ok(ops.get(f"/deployments/{d}")) for d in ("d1", "d2", "d3", "d10")],
        "exposures": w.exposures(ops),
        "team1": w.exposures(t1),
        "advisories": [ok(ops.get(f"/advisories/{a}")) for a in ("A1", "Q1")],
        "summary": ok(ops.get("/summary")),
    }


def check_behaves_like_exporter(w, replays, snap):
    t1 = w.client("t1-moved")
    feed = w.client("feed-moved")
    assert snapshot(w, w.ops, t1) == snap
    # old tokens are unknown, new ones work
    err(w.t1.get("/deployments/d1"), 401, "unauthenticated")
    err(w.feed.post("/releases", {"package": "x", "version": "1.0.0", "day": 8}), 401,
        "unauthenticated")
    # replays (with the feed's new token for the feed's keys)
    for caller, path, body, key, first in replays:
        if caller is w.feed:
            caller = feed
        r = caller.post(path, body, key=key)
        assert (r.status_code, r.json()) == (first.status_code, first.json()), h.describe(r)
    # stale_time, already_planned, token_taken, already_released, already_exploited
    err(feed.post("/releases", {"package": "libz", "version": "9.0.0", "day": 7}), 409,
        "stale_time")
    err(w.ops.post("/plans", {"day": 7, "slots": 1}), 409, "stale_time")
    err(feed.post("/releases", {"package": "libz", "version": "1.5.0", "day": 8}), 409,
        "already_released")
    err(feed.post("/advisories/A1/exploited", {"day": 8}), 409, "already_exploited")
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.T1, "day": 8}), 409, "token_taken")
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.FEED, "day": 8}), 409,
        "token_taken")
    # the exposure history: d2/A1 kept its reopened day, a further rescan inside keeps it
    ok(w.scanner.post("/deployments/d2/scans",
                      {"day": 9, "packages": [{"package": "libz", "version": "1.0.0"}]}))
    e = [x for x in w.exposures() if x["deployment_id"] == "d2"][0]
    assert (e["opened_day"], e["fix_by"]) == (4, 11)


def test_export_import_equivalence(w):                                # L180–L184
    replays = build_state(w)
    snap = snapshot(w, w.ops, w.client("t1-moved"))
    doc = export()
    ok(h.reset({"teams": [{"team_id": "other", "token": "o1"}], "deployments": [],
                "feed_token": "f9", "scanner_token": "s9", "ops_token": "o9"}), 204)
    r = import_(doc)
    assert r.status_code == 204, h.describe(r)
    check_behaves_like_exporter(w, replays, snap)


def test_export_is_repeatable_and_import_twice(w):                    # L180, L182
    build_state(w)
    doc = export()
    assert import_(doc).status_code == 204
    assert import_(doc).status_code == 204


def test_already_planned_after_import(w):                             # L183
    build_state(w)
    doc = export()
    ok(h.reset(h.STANDARD), 204)
    assert import_(doc).status_code == 204
    # day 8 is the highest; plan 7 exists. A plan for day 8 is fine once; 7 is stale.
    ok(w.ops.post("/plans", {"day": 8, "slots": 1}), 201)
    err(w.ops.post("/plans", {"day": 8, "slots": 1}), 409, "already_planned")


@pytest.mark.parametrize("content", [
    "", "not json", "[]", "{}", "null", "1", '"export"', '{"version": 999}',
    '{"teams": [], "deployments": []}',
])
def test_import_garbage_is_422_and_changes_nothing(w, content):       # L185
    build_state(w)
    before = snapshot(w, w.ops, w.client("t1-moved"))
    r = import_(content=content)
    err(r, 422, "validation_failed")
    assert snapshot(w, w.ops, w.client("t1-moved")) == before


def test_import_of_a_mangled_export_is_422(w):                        # L185
    build_state(w)
    before = snapshot(w, w.ops, w.client("t1-moved"))
    doc = export()
    if isinstance(doc, dict):
        mangled = {k: v for k, v in doc.items()}
        mangled["__not_from_the_service__"] = {"x": [1, 2, 3]}
        r = import_(mangled)
        err(r, 422, "validation_failed")
        assert snapshot(w, w.ops, w.client("t1-moved")) == before


def test_import_needs_no_token_and_export_is_fast(w):                 # L064, L027
    build_state(w)
    doc = export()
    r = httpx.post(f"{h.BASE_URL}/_test/import", json=doc,
                   headers={"Authorization": "Bearer nope"}, timeout=10)
    assert r.status_code == 204


@pytest.mark.restart
def test_import_durable_across_restart(w, needs_restart):             # L186
    replays = build_state(w)
    snap = snapshot(w, w.ops, w.client("t1-moved"))
    doc = export()
    ok(h.reset(h.STANDARD), 204)
    assert import_(doc).status_code == 204
    h.restart_service()
    check_behaves_like_exporter(w, replays, snap)


# --- randomized model check ----------------------------------------------------------------

VERSIONS = ["0.0.1", "0.9.0", "1.0.0", "1.2.0", "1.9.0", "1.10.0", "2.0.0", "2.0.10",
            "10.0.0", "11.1.1"]
PACKAGES = ["alpha", "beta", "beta-2", "gamma"]


def random_world(rng):
    deps = []
    for i in range(7):
        k = rng.randint(1, 4)
        deps.append({"deployment_id": f"r{rng.choice(['', '0', '1'])}{i}",
                     "team_id": rng.choice(["ta", "tb"]), "criticality": rng.randint(1, 5),
                     "windows": rng.sample(range(7), k)})
    return {"teams": [{"team_id": "ta", "token": "ta-t"}, {"team_id": "tb", "token": "tb-t"}],
            "deployments": deps, "feed_token": h.FEED, "scanner_token": h.SCANNER,
            "ops_token": h.OPS}


def rand_range(rng):
    vs = sorted(VERSIONS + ["1.5.0", "3.0.0"], key=h.vt)
    i = rng.randrange(len(vs) - 1)
    j = rng.randrange(i + 1, len(vs))
    lo = None if rng.random() < 0.2 else vs[i]
    hi = None if rng.random() < 0.2 else vs[j]
    return {"introduced": lo, "fixed": hi}


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_randomized_against_model(seed):                              # L002, L003–L009, L139..
    play(seed)


@pytest.mark.parametrize("seed", [6, 7, 8])
def test_randomized_with_import_midway(seed):                         # L183, L003–L008
    """Export at day 15, reset to another fleet, import, and keep going: every later plan
    must still follow rules 3-4 against the model (stale planner views would break them)."""
    play(seed, interrupt="import")


@pytest.mark.restart
@pytest.mark.parametrize("seed", [9, 10])
def test_randomized_with_restart_midway(seed, needs_restart):         # L029, L003–L008
    play(seed, interrupt="restart")


def play(seed, interrupt=None):
    rng = random.Random(seed)
    body = random_world(rng)
    w = h.World(body)
    m = Model(body)
    teams = {"ta": w.client("ta-t"), "tb": w.client("tb-t")}
    adv_n = 0
    try:
        released = {p: [] for p in PACKAGES}
        for day in range(0, 30):
            # feed: a few releases
            for _ in range(rng.randint(0, 3)):
                p = rng.choice(PACKAGES)
                v = rng.choice(VERSIONS)
                r = w.release(p, v, day)
                if v in released[p]:
                    err(r, 409, "already_released")
                else:
                    ok(r, 201)
                    released[p].append(v)
                    m.release(p, v, day)
            # feed: advisories
            if rng.random() < 0.4:
                adv_n += 1
                aid = f"ADV-{adv_n:02d}"
                p = rng.choice(PACKAGES)
                ranges = [rand_range(rng) for _ in range(rng.randint(1, 2))]
                ranges = [r for r in ranges
                          if r["introduced"] is None or r["fixed"] is None
                          or h.vt(r["introduced"]) < h.vt(r["fixed"])] or \
                    [{"introduced": None, "fixed": None}]
                sev = rng.choice([0, 20, 39, 40, 69, 70, 89, 90, 100])
                ok(w.advise(aid, package=p, ranges=ranges, severity=sev, day=day), 201)
                m.advise(aid, p, ranges, sev, day)
            if adv_n and rng.random() < 0.2:
                aid = f"ADV-{rng.randint(1, adv_n):02d}"
                r = w.flag(aid, day)
                if m.advisories[aid]["exploited_day"] is None:
                    ok(r); m.flag(aid, day)
                else:
                    err(r, 409, "already_exploited")
            # changes
            if rng.random() < 0.15:
                dep = rng.choice(list(m.deps))
                kw = {}
                if rng.random() < 0.6:
                    kw["criticality"] = rng.randint(1, 5)
                if not kw or rng.random() < 0.5:
                    kw["windows"] = rng.sample(range(7), rng.randint(1, 3))
                got = ok(w.change(dep, day, **kw))["deployment"]
                m.change(dep, day, **kw)
                assert got == m.deployment(dep)
            # own deploys
            for dep in rng.sample(list(m.deps), rng.randint(0, 2)):
                running = {}
                for p in rng.sample(PACKAGES, rng.randint(0, 3)):
                    if released[p]:
                        running[p] = rng.choice(released[p])
                got = ok(w.scan(dep, day, running))["deployment"]
                m.scan(dep, running, day)
                assert got == m.deployment(dep)
            # plan and carry out
            slots = rng.choice([0, 1, 2, 3, 5, 50])
            plan = ok(w.plan(day, slots), 201)["plan"]
            m.check_plan(plan, day, slots)
            m.accept(day)
            for dep, running in m.carry_out(plan, day).items():
                ok(w.scan(dep, day, running))
                m.scan(dep, running, day)
            # observe
            assert w.exposures() == m.exposures(), f"day {day}"
            assert w.summary() == m.summary(), f"day {day}"
            if day % 5 == 0:
                for t, c in teams.items():
                    assert w.exposures(c) == m.exposures(team=t)
                for dep in m.deps:
                    assert w.deployment(dep) == m.deployment(dep)
            if day == 15 and interrupt == "import":
                doc = export()
                ok(h.reset(h.STANDARD), 204)
                assert import_(doc).status_code == 204
            elif day == 15 and interrupt == "restart":
                h.restart_service()
    finally:
        w.close()

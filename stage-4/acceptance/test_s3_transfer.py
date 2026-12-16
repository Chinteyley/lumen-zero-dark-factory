"""Stage 3 state transfer: a stage-2 export imports into stage 3 (L450-L454, D34), a
stage-1 export sets the same `as_of` floor (D34), and a stage-3 export carries the whole
history and the requirements (L455, L180-L186).

The stage-2 tests need STAGE2_URL (run.sh starts <repo>/stage-2), the stage-1 ones
STAGE1_URL."""
from __future__ import annotations

import copy
import os

import httpx
import pytest

import helpers as h
from helpers import err, ok, req
from test_s3_as_of import DEPS, compare_all, story

STAGE1_URL = os.environ.get("STAGE1_URL", "").rstrip("/")
STAGE2_URL = os.environ.get("STAGE2_URL", "").rstrip("/")
needs_stage1 = pytest.mark.skipif(not STAGE1_URL, reason="STAGE1_URL not set")
needs_stage2 = pytest.mark.skipif(not STAGE2_URL, reason="STAGE2_URL not set")
PATHS = ("/exposures", "/summary", "/deployments/d1")


def export(base=None):
    r = httpx.get(f"{base or h.BASE_URL}/_test/export", timeout=h.LONG_TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r


def import_(doc=None, content=None):
    if content is not None:
        return httpx.post(f"{h.BASE_URL}/_test/import", content=content,
                          headers={"Content-Type": "application/json"}, timeout=h.LONG_TIMEOUT)
    return httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)


def with_via(rows):
    """Exposure rows as stage 3 shows them when nothing requires anything (L451), with the
    stage-4 `accepted_until` (L566, L591: an earlier stage has no acceptances)."""
    return [{"accepted_until": None, **r, "via": [r["package"]]} for r in rows]


def revised(advisory_reply):
    """An earlier stage's advisory record as stage 4 shows it (L511, L512, L591)."""
    return {"advisory": {"amended_day": None, "withdrawn_day": None,
                         **advisory_reply["advisory"]}}


# --- a stage-2 export ---------------------------------------------------------------------

def build_on_stage2(s2):
    """Stage-2 state with every kind of stored response; highest day 6."""
    replays = []

    def keep(caller, path, body, status):
        k = h.new_key()
        r = caller.post(path, body, key=k)
        assert r.status_code == status, h.describe(r)
        replays.append((caller.token, path, body, k, r))
        return r

    keep(s2.feed, "/releases", {"package": "libz", "version": "1.0.0", "day": 0}, 201)
    keep(s2.feed, "/releases", {"package": "libz", "version": "2.0.0", "day": 0}, 201)
    keep(s2.feed, "/releases", {"ecosystem": "heron", "package": "libz", "version": "1.0",
                                "day": 0}, 201)
    keep(s2.feed, "/releases", {"ecosystem": "heron", "package": "libz", "version": "2.0",
                                "day": 0}, 201)
    keep(s2.feed, "/releases", {"ecosystem": "wren", "package": "api", "version": "1.0.0",
                                "day": 0}, 201)
    keep(s2.feed, "/releases", {"ecosystem": "wren", "package": "libz", "version": "1.0.0",
                                "day": 0}, 201)
    keep(s2.feed, "/releases", {"package": "libz", "version": "1.0.0", "day": 0}, 409)
    keep(s2.feed, "/advisories", {"advisory_id": "A1", "package": "libz", "severity": 95,
                                  "likelihood": 10, "day": 1,
                                  "ranges": [{"introduced": None, "fixed": "2.0.0"}]}, 201)
    keep(s2.feed, "/advisories", {"advisory_id": "W1", "ecosystem": "wren", "package": "libz",
                                  "severity": 50, "likelihood": 10, "day": 1,
                                  "ranges": [{"introduced": None, "fixed": "9.0.0"}]}, 201)
    keep(s2.feed, "/advisories", {"advisory_id": "H1", "ecosystem": "heron", "package": "libz",
                                  "severity": 30, "likelihood": 10, "day": 1,
                                  "ranges": [{"introduced": None, "fixed": "2.0"}]}, 201)
    keep(s2.scanner, "/deployments/d3/scans", {"day": 2, "packages": [
        {"package": "libz", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "api", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "libz", "version": "1.0.0"}]}, 200)
    keep(s2.scanner, "/deployments/d1/scans", {"day": 3, "packages": [
        {"ecosystem": "heron", "package": "libz", "version": "1.0.0"}]}, 200)
    keep(s2.feed, "/advisories/A1/exploited", {"day": 4}, 200)
    keep(s2.ops, "/deployments/d3/changes", {"day": 4, "criticality": 4}, 200)
    keep(s2.feed, "/yanks", {"ecosystem": "heron", "package": "libz", "version": "2.0.0",
                             "day": 5}, 200)
    keep(s2.ops, "/freezes", {"deployment_id": "d2", "from": 7, "until": 7, "day": 5}, 201)
    keep(s2.ops, "/plans", {"day": 6, "slots": 2}, 201)
    keep(s2.feed, "/releases", {"package": "zz", "version": "1.0.0", "day": 2}, 409)
    return replays


def snap(w):
    return {
        "deployments": [ok(w.ops.get(f"/deployments/{d}")) for d in DEPS],
        "exposures": w.exposures(),
        "team1": w.exposures(w.t1),
        "advisories": [ok(w.ops.get(f"/advisories/{a}")) for a in ("A1", "W1", "H1")],
        "summary": ok(w.ops.get("/summary")),
    }


@pytest.fixture
def s2():
    world = h.World(base_url=STAGE2_URL)
    yield world
    world.close()


@pytest.fixture
def from_stage2(s2):
    replays = build_on_stage2(s2)
    before = snap(s2)
    raw = export(STAGE2_URL)
    return replays, before, raw


def check_stage2_import(w, replays, before, floor=6):
    got = snap(w)
    want = copy.deepcopy(before)
    want["exposures"] = with_via(want["exposures"])
    want["team1"] = with_via(want["team1"])
    want["advisories"] = [revised(a) for a in want["advisories"]]
    assert got == want, "L452: the quarter continues from the stage-2 state"
    callers = {h.FEED: w.feed, h.SCANNER: w.scanner, h.OPS: w.ops}
    for token, path, body, key, first in replays:                      # L453
        again = callers[token].post(path, body, key=key)
        assert again.status_code == first.status_code, h.describe(again)
        assert again.json() == first.json(), (
            f"L453 stored stage-2 response changed:\nfirst {first.text}\nagain {again.text}")
        assert "requires" not in again.text
    # L454 floor
    for path in PATHS:
        err(w.ops.get(path, params={"as_of": floor - 1}), 422, "validation_failed")
        err(w.ops.get(path, params={"as_of": 0}), 422, "validation_failed")
        ok(w.ops.get(path, params={"as_of": floor}))
    assert w.exposures(as_of=floor) == w.exposures()
    assert w.summary(as_of=floor) == w.summary()
    for dep in DEPS:
        assert w.deployment(dep, as_of=floor) == w.deployment(dep)
    # L451: nothing requires anything: wren libz is top-level beside wren api
    rows = {e["advisory_id"]: e for e in w.exposures() if e["deployment_id"] == "d3"}
    assert rows["W1"]["via"] == ["libz"]
    # the quarter continues (L452)
    err(w.release("libz", "3.0.0", floor - 1), 409, "stale_time")
    err(w.release("libz", "2.0.0", floor), 409, "already_released")
    err(w.yank("libz", "2.0", floor, eco="heron"), 409, "already_yanked")
    err(w.plan(floor, 1), 409, "already_planned")
    err(w.flag("A1", floor), 409, "already_exploited")


def continue_after_floor(w, floor=6):
    """New stage-3 requests after the floor: as_of between floor and the new day works."""
    r = ok(w.release("api", "2.0.0", floor + 1, eco="wren", requires=[req("libz", "1.0.0")]),
           201)
    assert r["release"]["requires"] == [req("libz", "1.0.0")]
    ok(w.scan("d3", floor + 2, {"libz": "1.0.0", ("wren", "api"): "2.0.0",
                                ("wren", "libz"): "1.0.0"}))
    before = {e["advisory_id"]: e["via"] for e in w.exposures(as_of=floor + 1)
              if e["deployment_id"] == "d3"}
    after = {e["advisory_id"]: e["via"] for e in w.exposures(as_of=floor + 2)
             if e["deployment_id"] == "d3"}
    assert before["W1"] == ["libz"] and after["W1"] == ["api"]
    err(w.ops.get("/summary", params={"as_of": floor - 1}), 422, "validation_failed")
    assert w.summary(as_of=floor)["day"] == floor


@needs_stage2
def test_stage2_export_imports(w, from_stage2):                         # L450-L454, D34
    replays, before, raw = from_stage2
    ok(w.release("other", "1.0.0", 50), 201)                     # state to be replaced
    r = import_(content=raw.content)
    assert r.status_code == 204, h.describe(r)
    check_stage2_import(w, replays, before)
    continue_after_floor(w)


@needs_stage2
def test_stage2_replays_byte_for_byte(w, from_stage2):                   # L453, D25
    replays, _, raw = from_stage2
    assert import_(content=raw.content).status_code == 204
    callers = {h.FEED: w.feed, h.SCANNER: w.scanner, h.OPS: w.ops}
    for token, path, body, key, first in replays:
        again = callers[token].post(path, body, key=key)
        assert again.content == first.content, (
            f"L453 not exactly as it was:\nfirst {first.content!r}\nagain {again.content!r}")


@needs_stage2
def test_stage2_import_then_stage3_export_keeps_floor(w, from_stage2):   # D34, L455
    replays, before, raw = from_stage2
    assert import_(content=raw.content).status_code == 204
    doc3 = export().json()
    ok(h.reset(h.STANDARD), 204)
    assert import_(doc3).status_code == 204
    check_stage2_import(w, replays, before)
    continue_after_floor(w)
    doc3b = export().json()
    ok(h.reset(h.STANDARD), 204)
    assert import_(doc3b).status_code == 204
    err(w.ops.get("/summary", params={"as_of": 5}), 422, "validation_failed")
    assert w.summary(as_of=7)["day"] == 7


@needs_stage2
def test_stage2_export_mangled_422(w, from_stage2):                       # L185, L450
    _, _, raw = from_stage2
    b = story(w)
    doc = raw.json()
    variants = []
    if isinstance(doc, dict):
        variants.append({**doc, "__not_from_the_service__": True})
        for k in list(doc)[:6]:
            variants.append({kk: vv for kk, vv in doc.items() if kk != k})
    for bad in variants:
        err(import_(bad), 422, "validation_failed")
    compare_all(w, b.m)


@needs_stage2
@pytest.mark.restart
def test_stage2_import_durable(w, from_stage2, needs_restart):           # L186, L454
    replays, before, raw = from_stage2
    assert import_(content=raw.content).status_code == 204
    h.restart_service()
    check_stage2_import(w, replays, before)


# --- a stage-1 export: the same floor (D34) -------------------------------------------------

@needs_stage1
def test_stage1_import_sets_floor(w):                                    # L450, D34
    s1 = h.World(base_url=STAGE1_URL)
    try:
        ok(s1.release("libz", "1.0.0", 0), 201)
        ok(s1.advise("A1", day=2), 201)
        ok(s1.scan("d3", 4, {"libz": "1.0.0"}))
        raw = export(STAGE1_URL)
    finally:
        s1.close()
    assert import_(content=raw.content).status_code == 204
    for path in PATHS:
        err(w.ops.get(path, params={"as_of": 3}), 422, "validation_failed")
        ok(w.ops.get(path, params={"as_of": 4}))
    assert w.exposures(as_of=4) == w.exposures()
    assert w.exposures()[0]["via"] == ["libz"]
    ok(w.release("x", "1.0.0", 6), 201)
    assert w.summary(as_of=5)["day"] == 5


def refused_higher_day(world):
    """Highest accepted day 4, then a refused request stored with day 9 (D38)."""
    ok(world.release("libz", "1.0.0", 0), 201)
    ok(world.scan("d3", 4, {"libz": "1.0.0"}))
    err(world.release("libz", "1.0.0", 9), 409, "already_released")


def check_floor_4(w):
    for path in ("/exposures", "/summary", "/deployments/d3"):
        err(w.ops.get(path, params={"as_of": 3}), 422, "validation_failed")
        ok(w.ops.get(path, params={"as_of": 4}))
        for day in (5, 9):
            err(w.ops.get(path, params={"as_of": day}), 422, "validation_failed")
    assert w.summary(as_of=4)["day"] == 4
    ok(w.release("x", "1.0.0", 6), 201)
    assert w.summary(as_of=5)["day"] == 5


@needs_stage2
def test_stage2_refused_higher_day_does_not_raise_floor(w, s2):          # D38, D34
    refused_higher_day(s2)
    assert import_(content=export(STAGE2_URL).content).status_code == 204
    check_floor_4(w)


@needs_stage1
def test_stage1_refused_higher_day_does_not_raise_floor(w):              # D38, D34
    s1 = h.World(base_url=STAGE1_URL)
    try:
        refused_higher_day(s1)
        raw = export(STAGE1_URL)
    finally:
        s1.close()
    assert import_(content=raw.content).status_code == 204
    check_floor_4(w)


# --- a stage-3 export: history and requirements (L455) --------------------------------------

def test_stage3_round_trip_answers_every_as_of(w):                       # L455, D34
    b = story(w)
    k = h.new_key()
    body = {"ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 12,
            "requires": [req("libz", "1.0.0", None)]}
    first = w.feed.post("/releases", body, key=k)
    ok(first, 201)
    b.m.release(("wren", "app"), "1.0.0", 12, body["requires"])
    raw = export()
    ok(h.reset({"teams": [{"team_id": "o", "token": "o1"}], "deployments": [],
                "feed_token": "f9", "scanner_token": "s9", "ops_token": "o9"}), 204)
    r = import_(content=raw.content)
    assert r.status_code == 204, h.describe(r)
    compare_all(w, b.m)
    again = w.feed.post("/releases", body, key=k)
    assert again.status_code == 201 and again.json() == first.json()


def test_stage3_round_trip_keeps_requirements(w):                         # L455, L420, L412
    for v in ("1.0.0", "1.1.0"):
        ok(w.release("libz", v, 0), 201)
    ok(w.release("api", "1.0.0", 0, requires=[req("libz", None, "1.1.0")]), 201)
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": "1.1.0"}], day=0), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0", "api": "1.0.0"}))
    raw = export()
    ok(h.reset(h.STANDARD), 204)
    assert import_(content=raw.content).status_code == 204
    assert w.exposures()[0]["via"] == ["api"]
    assert ok(w.plan(1, 5), 201)["plan"]["upgrades"] == [], \
        "L425: api 1.0.0 still requires libz below 1.1.0 after the import"


def test_stage3_mangled_export_422(w):                                   # L185
    b = story(w)
    doc = export().json()
    variants = []
    if isinstance(doc, dict):
        variants.append({**doc, "__not_from_the_service__": True})
        for k in list(doc)[:8]:
            variants.append({kk: vv for kk, vv in doc.items() if kk != k})
    for bad in variants:
        err(import_(bad), 422, "validation_failed")
    compare_all(w, b.m)


@pytest.mark.restart
def test_stage3_import_durable(w, needs_restart):                         # L444, L186, L455
    b = story(w)
    raw = export()
    ok(h.reset(h.STANDARD), 204)
    assert import_(content=raw.content).status_code == 204
    h.restart_service()
    compare_all(w, b.m)

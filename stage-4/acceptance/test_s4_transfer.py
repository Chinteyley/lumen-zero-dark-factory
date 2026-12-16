"""Stage 4 state transfer: a stage-3 export imports into stage 4 (L590-L594, D45), and a
stage-4 export carries late scans, revisions, late flags and acceptances so every `as_of`
and `known` read is answered the same (L595, L180-L186).

The stage-3 tests need STAGE3_URL (run.sh starts <repo>/stage-3)."""
from __future__ import annotations

import os

import httpx
import pytest

import helpers as h
from helpers import err, ok, req
from s4 import S4

STAGE3_URL = os.environ.get("STAGE3_URL", "").rstrip("/")
needs_stage3 = pytest.mark.skipif(not STAGE3_URL, reason="STAGE3_URL not set")
R12 = [{"introduced": "1.0.0", "fixed": "2.0.0"}]
DEPS = ("d1", "d10", "d2", "d3")


def export(base=None):
    r = httpx.get(f"{base or h.BASE_URL}/_test/export", timeout=h.LONG_TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r


def import_(doc=None, content=None):
    if content is not None:
        return httpx.post(f"{h.BASE_URL}/_test/import", content=content,
                          headers={"Content-Type": "application/json"}, timeout=h.LONG_TIMEOUT)
    return httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)


def stage4_rows(rows):
    return [{**r, "accepted_until": None} for r in rows]


def stage4_advisory(reply):
    return {"advisory": {**reply["advisory"], "amended_day": None, "withdrawn_day": None}}


# --- a stage-3 export (L590-L594) -----------------------------------------------------------

def build_on_stage3(s3):
    """Stage-3 state with history over days 0-12, and stored responses of every kind."""
    replays = []

    def keep(caller, path, body, status):
        k = h.new_key()
        r = caller.post(path, body, key=k)
        assert r.status_code == status, h.describe(r)
        replays.append((caller.token, path, body, k, r))
        return r

    for v in ("1.0.0", "1.5.0", "2.0.0"):
        keep(s3.feed, "/releases", {"package": "libz", "version": v, "day": 0}, 201)
    keep(s3.feed, "/releases", {"package": "api", "version": "1.0.0", "day": 0,
                                "requires": [req("libz", "1.0.0")]}, 201)
    keep(s3.feed, "/advisories", {"advisory_id": "A1", "package": "libz", "ranges": R12,
                                  "severity": 95, "likelihood": 10, "day": 1}, 201)
    keep(s3.feed, "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": R12,
                                  "severity": 30, "likelihood": 10, "day": 2}, 201)
    keep(s3.scanner, "/deployments/d3/scans", {"day": 2, "packages": [
        {"package": "libz", "version": "1.0.0"}, {"package": "api", "version": "1.0.0"}]}, 200)
    keep(s3.scanner, "/deployments/d1/scans", {"day": 4, "packages": [
        {"package": "libz", "version": "1.5.0"}]}, 200)
    keep(s3.feed, "/advisories/A1/exploited", {"day": 5}, 200)
    keep(s3.feed, "/advisories/A1/exploited", {"day": 6}, 409)
    keep(s3.ops, "/deployments/d3/changes", {"day": 6, "criticality": 4}, 200)
    keep(s3.scanner, "/deployments/d1/scans", {"day": 9, "packages": [
        {"package": "libz", "version": "2.0.0"}]}, 200)
    keep(s3.ops, "/plans", {"day": 10, "slots": 2}, 201)
    keep(s3.ops, "/freezes", {"deployment_id": "d2", "from": 14, "until": 15, "day": 12}, 201)
    keep(s3.feed, "/releases", {"package": "zz", "version": "1.0.0", "day": 3}, 409)
    return replays


def reads(w, day):
    return {d: {"exposures": w.exposures(as_of=d), "summary": w.summary(as_of=d),
                "deployments": [w.deployment(x, as_of=d) for x in DEPS]}
            for d in range(day + 1)}


@pytest.fixture
def s3():
    world = h.World(base_url=STAGE3_URL)
    yield world
    world.close()


@pytest.fixture
def from_stage3(s3):
    replays = build_on_stage3(s3)
    before = reads(s3, 12)
    advisories = {a: ok(s3.ops.get(f"/advisories/{a}")) for a in ("A1", "A2")}
    raw = export(STAGE3_URL)
    return replays, before, advisories, raw


@needs_stage3
def test_stage3_export_imports(w, from_stage3):                          # L590-L593
    replays, before, advisories, raw = from_stage3
    ok(w.release("other", "1.0.0", 50), 201)                      # replaced by the import
    r = import_(content=raw.content)
    assert r.status_code == 204, h.describe(r)
    for d, want in before.items():                                # L592: history continues
        assert w.exposures(as_of=d) == stage4_rows(want["exposures"]), f"as_of {d}"
        assert w.summary(as_of=d) == want["summary"], f"as_of {d}"
        assert [w.deployment(x, as_of=d) for x in DEPS] == want["deployments"]
    for a, reply in advisories.items():                           # L591
        assert ok(w.ops.get(f"/advisories/{a}")) == stage4_advisory(reply)
    assert all(r["accepted_until"] is None for r in w.exposures())
    callers = {h.FEED: w.feed, h.SCANNER: w.scanner, h.OPS: w.ops}
    for token, path, body, key, first in replays:                 # L593
        again = callers[token].post(path, body, key=key)
        assert (again.status_code, again.json()) == (first.status_code, first.json()), (
            f"L593 stored stage-3 response changed:\nfirst {first.text}\nagain {again.text}")
        assert "amended_day" not in again.text and "accepted_until" not in again.text
    assert w.summary()["day"] == 12
    err(w.release("libz", "9.0.0", 11), 409, "stale_time")
    err(w.flag("A1", 12), 409, "already_exploited")
    err(w.plan(10, 1), 409, "stale_time")


@needs_stage3
def test_stage3_import_floor_for_scans_and_known(w, from_stage3):        # L594, D45
    _, before, _, raw = from_stage3
    assert import_(content=raw.content).status_code == 204
    err(w.scan("d3", 11, {"libz": "1.0.0"}), 409, "stale_time")
    err(w.scan("d3", 0, {"libz": "1.0.0"}), 409, "stale_time")
    for path in ("/exposures", "/summary"):
        err(w.ops.get(path, params={"as_of": 5, "known": 11}), 422, "validation_failed")
        ok(w.ops.get(path, params={"as_of": 5, "known": 12}))
    assert w.exposures(as_of=5, known=12) == stage4_rows(before[5]["exposures"])
    ok(w.release("tick", "1.0.0", 20), 201)
    err(w.scan("d3", 11, {"libz": "1.0.0"}), 409, "stale_time")     # the floor, not 14 days
    ok(w.scan("d3", 12, {"libz": "2.0.0"}))
    err(w.ops.get("/summary", params={"as_of": 5, "known": 11}), 422, "validation_failed")
    assert w.summary(as_of=5, known=12) == before[5]["summary"]
    assert w.exposures(as_of=12, known=19) == stage4_rows(before[12]["exposures"])
    assert w.exposures(as_of=12, known=20) == [r for r in w.exposures(as_of=12)]
    assert all(r["deployment_id"] != "d3" for r in w.exposures(as_of=12, known=20))


@needs_stage3
def test_stage3_import_then_stage4_requests(w, from_stage3):             # L592, L500-L560
    _, _, _, raw = from_stage3
    assert import_(content=raw.content).status_code == 204
    a = ok(w.amend("A2", 12, severity=75))["advisory"]
    assert (a["amended_day"], a["published_day"], a["severity"]) == (12, 2, 75)
    r = ok(w.accept("d3", "A1", 20, 12), 201)
    assert r["acceptance"]["from"] == 12
    rows = {x["advisory_id"]: x for x in w.exposures() if x["deployment_id"] == "d3"}
    assert rows["A1"]["accepted_until"] == 20 and rows["A2"]["fix_by"] == 2 + 30
    ok(w.withdraw("A2", 13))
    assert all(x["advisory_id"] == "A1" for x in w.exposures())


@needs_stage3
def test_stage3_mangled_422(w, from_stage3):                             # L185, L590
    _, _, _, raw = from_stage3
    doc = raw.json()
    assert isinstance(doc, dict)
    err(import_({**doc, "__not_from_the_service__": 1}), 422, "validation_failed")
    for k in list(doc)[:8]:
        err(import_({kk: vv for kk, vv in doc.items() if kk != k}), 422, "validation_failed")


# --- a stage-4 export (L595) ----------------------------------------------------------------

def stage4_story(w):
    b = S4(w)
    for v in ("1.0.0", "1.2.0", "2.0.0", "3.0.0"):
        b.rel("libz", v)
    b.rel("api", "1.0.0", requires=[req("libz", "1.0.0", None)])
    b.rel("libz", "1.0", eco="heron")
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.adv("H1", "libz", ranges=[{"introduced": None, "fixed": "2.0"}], eco="heron", day=1)
    b.scan("d3", {"libz": "1.0.0", "api": "1.0.0", ("heron", "libz"): "1.0"}, 2)
    b.scan("d1", {"libz": "1.2.0"}, 6)
    b.amend("A1", 7, severity=95)
    b.rel("tick", "1.0.0", day=9)
    b.scan("d1", {"libz": "1.0.0"}, 3)                          # late
    b.scan("d3", {"libz": "2.0.0"}, 5)                          # late, splits d3/A1
    b.flag("A1", 10, since=4)                                   # late flag
    b.accept("d1", "A1", 14, 10)
    b.adv("A3", ranges=[{"introduced": "1.2.0", "fixed": None}], severity=20, day=11)
    b.withdraw("A3", 12)
    b.amend("A1", 12, ranges=[{"introduced": "1.0.0", "fixed": "3.0.0"}])
    b.plan(12, 2)
    b.scan("d2", {"libz": "1.2.0"}, 4)                          # late, first scan
    return b


def test_stage4_round_trip_answers_everything(w):                        # L595, L556
    b = stage4_story(w)
    k = h.new_key()
    first = w.accept("d1", "A1", 20, 12, key=k)
    ok(first, 201)
    b.m.acceptance("d1", "A1", 20, 12)
    raw = export()
    ok(h.reset({"teams": [{"team_id": "o", "token": "o1"}], "deployments": [],
                "feed_token": "f9", "scanner_token": "s9", "ops_token": "o9"}), 204)
    r = import_(content=raw.content)
    assert r.status_code == 204, h.describe(r)
    b.compare_all(ecos=("plain", "heron"))
    again = w.accept("d1", "A1", 20, 12, key=k)
    assert (again.status_code, again.json()) == (201, first.json())
    # late scans keep their 14 days after a stage-4 import (no floor)
    b.scan("d10", {"libz": "1.0.0"}, 0)
    b.compare_all(ecos=("plain", "heron"))


def test_stage4_mangled_export_422(w):                                   # L185
    b = stage4_story(w)
    doc = export().json()
    assert isinstance(doc, dict)
    err(import_({**doc, "__not_from_the_service__": True}), 422, "validation_failed")
    for k in list(doc)[:8]:
        err(import_({kk: vv for kk, vv in doc.items() if kk != k}), 422, "validation_failed")
    b.compare_all(ecos=("plain", "heron"))


@pytest.mark.restart
def test_stage4_import_durable(w, needs_restart):                        # L595, L186
    b = stage4_story(w)
    raw = export()
    ok(h.reset(h.STANDARD), 204)
    assert import_(content=raw.content).status_code == 204
    h.restart_service()
    b.compare_all(ecos=("plain", "heron"))


# --- D50: what earlier plans attempted survives import and restart -------------------------

def attempts_story(w):
    """Three teams' deployments with closable exposures, plans on days 1-2 that nobody
    carries out (L575), and a late scan of a planned deployment that changes nothing now."""
    b = S4(w)
    for v in ("1.0.0", "1.1.0", "2.0.0", "3.0.0"):
        b.rel("libz", v)
        b.rel("zlib", v)
    b.adv("A1", ranges=R12, severity=95, day=0)
    b.adv("Z1", "zlib", ranges=[{"introduced": None, "fixed": "3.0.0"}], severity=60, day=0)
    for dep in ("d1", "d2", "d3", "d10"):
        b.scan(dep, {"libz": "1.0.0", "zlib": "1.1.0"}, 0)
    b.plan(1, 2)
    b.plan(2, 2)
    b.scan("d3", {"libz": "1.0.0", "zlib": "1.1.0"}, 1)      # late, same packages
    return b


def next_plans(w, start, days=3, slots=2):
    return [ok(w.plan(d, slots), 201)["plan"] for d in range(start, start + days)]


def test_plans_after_import_equal_plans_without(w):                      # D50, L595, L592
    attempts_story(w)
    raw = export()
    want = next_plans(w, 3)
    ok(h.reset(h.STANDARD), 204)
    assert import_(content=raw.content).status_code == 204
    assert next_plans(w, 3) == want, "D50: recent attempts must be restored by the import"


@pytest.mark.restart
def test_plans_after_restart_equal_plans_without(w, needs_restart):      # D50, L029
    attempts_story(w)
    raw = export()
    want = next_plans(w, 3)
    ok(h.reset(h.STANDARD), 204)
    assert import_(content=raw.content).status_code == 204
    h.restart_service()
    assert next_plans(w, 3) == want, "D50: recent attempts must survive a restart"

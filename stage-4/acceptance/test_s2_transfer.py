"""Stage 2 state transfer: the stage-2 export carries yanks and freezes (L283, L180-L186),
and a stage-1 export imports into stage 2 (L280-L282, D25).

The stage-1 tests need STAGE1_URL: a running stage-1 service (run.sh starts one from the
checkout's stage-1/ when ACCEPT_STAGE1=1)."""
from __future__ import annotations

import copy
import os

import httpx
import pytest

import helpers as h
from helpers import err, ok
from test_transfer_model import build_state, snapshot

STAGE1_URL = os.environ.get("STAGE1_URL", "").rstrip("/")
needs_stage1 = pytest.mark.skipif(not STAGE1_URL, reason="STAGE1_URL not set")


def export(base=None):
    r = httpx.get(f"{base or h.BASE_URL}/_test/export", timeout=h.TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r


def import_(doc=None, content=None):
    if content is not None:
        return httpx.post(f"{h.BASE_URL}/_test/import", content=content,
                          headers={"Content-Type": "application/json"}, timeout=h.LONG_TIMEOUT)
    return httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)


def same(r1, r2):
    assert r1.status_code == r2.status_code and h.canonical(r1.json()) == \
        h.canonical(r2.json()), f"first {r1.status_code} {r1.text[:300]}\nagain {h.describe(r2)}"


# --- stage-2 export with yanks and freezes ---------------------------------------------------

def build_s2_state(w):
    replays = []
    for v in ("1.0", "2.0", "3.0"):
        ok(w.release("libz", v, 0, eco="heron"), 201)
    ok(w.release("libz", "1.0.0", 0, eco="wren"), 201)
    ok(w.advise("H1", ranges=[{"introduced": None, "fixed": "2.0"}], severity=95, eco="heron",
                day=0), 201)
    ok(w.scan("d1", 0, {("heron", "libz"): "1.0.0", ("wren", "libz"): "1.0.0"}))
    ok(w.scan("d3", 0, {("heron", "libz"): "0!1"}))
    k = h.new_key()
    r = w.yank("libz", "2.0.0", 1, eco="heron", key=k)
    ok(r)
    replays.append((w.feed, "/yanks", {"ecosystem": "heron", "package": "libz",
                                       "version": "2.0.0", "day": 1}, k, r))
    k = h.new_key()
    r = w.yank("libz", "9.0", 1, eco="heron", key=k)
    err(r, 409, "unknown_release")
    replays.append((w.feed, "/yanks", {"ecosystem": "heron", "package": "libz",
                                       "version": "9.0", "day": 1}, k, r))
    k = h.new_key()
    r = w.freeze("d3", 7, 8, 2, key=k)
    ok(r, 201)
    replays.append((w.ops, "/freezes", {"deployment_id": "d3", "from": 7, "until": 8, "day": 2},
                    k, r))
    k = h.new_key()
    r = w.freeze("d1", 14, 14, 2, caller=w.t1, key=k)
    ok(r, 201)
    replays.append((w.t1, "/freezes", {"deployment_id": "d1", "from": 14, "until": 14,
                                       "day": 2}, k, r))
    return replays


def snap2(w):
    return {
        "deployments": [ok(w.ops.get(f"/deployments/{d}")) for d in ("d1", "d2", "d3", "d10")],
        "exposures": w.exposures(),
        "team1": w.exposures(w.t1),
        "advisories": [ok(w.ops.get("/advisories/H1"))],
        "summary": ok(w.ops.get("/summary")),
    }


def check_s2_after_import(w, replays, snap):
    assert snap2(w) == snap
    for caller, path, body, key, first in replays:
        same(first, caller.post(path, body, key=key))
    err(w.yank("libz", "2.0", 2, eco="heron"), 409, "already_yanked")
    err(w.yank("libz", "1.0", 1, eco="heron"), 409, "stale_time")
    # day 7 (Sun): d1 in its window, d3 frozen; upgrade to 3.0, never the yanked 2.0
    p = ok(w.plan(7, 5), 201)["plan"]
    assert p["upgrades"] == [{"deployment_id": "d1", "ecosystem": "heron", "package": "libz",
                              "version": "3.0"}]
    p = ok(w.plan(14, 5), 201)["plan"]           # d1 frozen on 14, d3 runs every day
    assert p["upgrades"] == [{"deployment_id": "d3", "ecosystem": "heron", "package": "libz",
                              "version": "3.0"}]


def test_stage2_export_import_keeps_yanks_and_freezes(w):         # L283, L180-L184
    replays = build_s2_state(w)
    snap = snap2(w)
    doc = export().json()
    ok(h.reset({"teams": [{"team_id": "o", "token": "o1"}], "deployments": [],
                "feed_token": "f9", "scanner_token": "s9", "ops_token": "o9"}), 204)
    assert import_(doc).status_code == 204
    check_s2_after_import(w, replays, snap)


def test_stage2_export_mangled_422(w):                               # L185, L283
    build_s2_state(w)
    before = snap2(w)
    doc = export().json()
    bad = copy.deepcopy(doc)
    if isinstance(bad, dict):
        bad["__not_from_the_service__"] = 1
        err(import_(bad), 422, "validation_failed")
    assert snap2(w) == before


@pytest.mark.restart
def test_stage2_import_durable_across_restart(w, needs_restart):    # L186, L283
    replays = build_s2_state(w)
    snap = snap2(w)
    doc = export().json()
    ok(h.reset(h.STANDARD), 204)
    assert import_(doc).status_code == 204
    h.restart_service()
    check_s2_after_import(w, replays, snap)


# --- a stage-1 export into stage 2 ----------------------------------------------------------

def plainify(obj):
    """Stage-1 records as stage 3 shows them: `ecosystem: plain` beside every package, and
    (stage 3, L411/L451) `via` naming the exposure's own package, as nothing requires."""
    if isinstance(obj, list):
        return [plainify(x) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "package" and "ecosystem" not in obj and isinstance(v, str):
                out["ecosystem"] = "plain"
            out[k] = plainify(v)
        if "advisory_id" in obj and "opened_day" in obj and "via" not in obj:
            out["via"] = [obj["package"]]
        if "advisory_id" in obj and "opened_day" in obj:      # S4 L566, L591
            out.setdefault("accepted_until", None)
        if "advisory_id" in obj and "published_day" in obj:   # S4 L511, L512, L591
            out.setdefault("amended_day", None)
            out.setdefault("withdrawn_day", None)
        return out
    return obj


@pytest.fixture
def s1():
    world = h.World(base_url=STAGE1_URL)
    yield world
    world.close()


def stage1_export(s1):
    replays = build_state(s1)
    snap = snapshot(s1, s1.ops, s1.client("t1-moved"))
    raw = export(STAGE1_URL)
    return replays, snap, raw


def check_stage1_import(w, replays, snap):
    t1 = w.client("t1-moved")
    feed = w.client("feed-moved")
    got = snapshot(w, w.ops, t1)
    assert got == plainify(snap), "L281: stage-1 state must read as plain packages"
    err(w.t1.get("/deployments/d1"), 401, "unauthenticated")
    err(w.feed.post("/releases", {"package": "x", "version": "1.0.0", "day": 8}), 401,
        "unauthenticated")
    by_token = {h.FEED: feed, h.OPS: w.ops, h.SCANNER: w.scanner}
    for caller, path, body, key, first in replays:          # L282: exactly as it was
        again = by_token[caller.token].post(path, body, key=key)
        assert again.status_code == first.status_code, h.describe(again)
        assert h.canonical(again.json()) == h.canonical(first.json()), (
            f"L282 stored stage-1 response changed:\nfirst {first.text}\nagain {again.text}")
        assert again.content == first.content, (
            f"L282/D25 not byte-for-byte:\nfirst {first.content!r}\nagain {again.content!r}")
    # the quarter continues (L281)
    err(feed.post("/releases", {"package": "libz", "version": "9.0.0", "day": 7}), 409,
        "stale_time")
    err(w.ops.post("/plans", {"day": 7, "slots": 1}), 409, "stale_time")
    err(feed.post("/releases", {"package": "libz", "version": "1.5.0", "day": 8}), 409,
        "already_released")
    err(feed.post("/releases", {"ecosystem": "plain", "package": "libz", "version": "1.5.0",
                                "day": 8}), 409, "already_released")
    err(feed.post("/advisories/A1/exploited", {"day": 8}), 409, "already_exploited")
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.T1, "day": 8}), 409, "token_taken")
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.FEED, "day": 8}), 409,
        "token_taken")
    ok(w.scanner.post("/deployments/d2/scans",
                      {"day": 9, "packages": [{"package": "libz", "version": "1.0.0"}]}))
    e = [x for x in w.exposures() if x["deployment_id"] == "d2"][0]
    assert (e["ecosystem"], e["opened_day"], e["fix_by"]) == ("plain", 4, 11)
    # stage-2 features work on the imported packages
    y = ok(feed.post("/yanks", {"package": "libz", "version": "2.0.0", "day": 9}))
    assert y == {"yank": {"ecosystem": "plain", "package": "libz", "version": "2.0.0",
                          "day": 9}}
    ok(feed.post("/releases", {"ecosystem": "heron", "package": "libz", "version": "1.0",
                               "day": 9}), 201)
    ok(w.freeze("d3", 9, 9, 9), 201)
    p = ok(w.plan(9, 10), 201)["plan"]
    assert all(set(u) == {"deployment_id", "ecosystem", "package", "version"}
               for u in p["upgrades"])
    assert all(u["deployment_id"] != "d3" and u["version"] != "2.0.0" for u in p["upgrades"])


@needs_stage1
def test_stage1_export_imports_into_stage2(w, s1):                  # L280-L282, D25
    replays, snap, raw = stage1_export(s1)
    ok(h.reset(h.STANDARD), 204)
    ok(w.release("other", "1.0.0", 50), 201)                   # state to be replaced
    r = import_(content=raw.content)
    assert r.status_code == 204, h.describe(r)
    check_stage1_import(w, replays, snap)


@needs_stage1
def test_stage1_import_then_stage2_export_reimports(w, s1):         # D25, L180, L283
    replays, snap, raw = stage1_export(s1)
    assert import_(content=raw.content).status_code == 204
    doc2 = export().json()
    ok(h.reset(h.STANDARD), 204)
    r = import_(doc2)
    assert r.status_code == 204, h.describe(r)
    check_stage1_import(w, replays, snap)


@needs_stage1
def test_stage1_export_mangled_is_422_and_changes_nothing(w, s1):    # L185, D25
    _, _, raw = stage1_export(s1)
    build_s2_state(w)
    before = snap2(w)
    doc = raw.json()
    variants = []
    if isinstance(doc, dict):
        extra = dict(doc)
        extra["__not_from_the_service__"] = True
        variants.append(extra)
        for k in list(doc)[:6]:
            variants.append({kk: vv for kk, vv in doc.items() if kk != k})
    for bad in variants:
        err(import_(bad), 422, "validation_failed")
        assert snap2(w) == before


@needs_stage1
@pytest.mark.restart
def test_stage1_import_durable_across_restart(w, s1, needs_restart):  # L186, L282
    replays, snap, raw = stage1_export(s1)
    assert import_(content=raw.content).status_code == 204
    h.restart_service()
    check_stage1_import(w, replays, snap)

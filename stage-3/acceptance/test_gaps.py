"""Gaps found by the builder's second read (main @ 425ba6e) and decision D16."""
from __future__ import annotations

import httpx

import helpers as h
from helpers import err, ok


def export():
    r = httpx.get(f"{h.BASE_URL}/_test/export", timeout=h.LONG_TIMEOUT)
    assert r.status_code == 200, h.describe(r)
    return r.json()


def import_(doc):
    return httpx.post(f"{h.BASE_URL}/_test/import", json=doc, timeout=h.LONG_TIMEOUT)


# gap 1: token before key replay (L055, L082, L171) -------------------------------------

def test_old_token_cannot_replay_its_key_after_rotation(w):
    k = h.new_key()
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    ok(w.feed.post("/releases", body, key=k), 201)
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-r", "day": 0}))
    err(w.feed.post("/releases", body, key=k), 401, "unauthenticated")


# gap 2: stale before state for /tokens and /exploited (L055, L032) ----------------------

def test_stale_before_token_and_exploited_refusals(w):
    ok(w.advise("A1", day=0), 201)
    ok(w.flag("A1", 0))
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.ops.post("/tokens", {"team_id": "t9", "token": "n1", "day": 4}), 409, "stale_time")
    err(w.ops.post("/tokens", {"team_id": "t1", "token": h.OPS, "day": 4}), 409, "stale_time")
    err(w.flag("A1", 4), 409, "stale_time")


# gap 3: path before key reuse (L055, L174) ----------------------------------------------

def test_unknown_path_id_beats_key_reuse(w):
    k = h.new_key()
    ok(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": []}, key=k))
    err(w.scanner.post("/deployments/nope/scans", {"day": 0, "packages": []}, key=k),
        404, "not_found")


# gap 4: more refusal kinds never raise the day, nor do their replays (L033) -----------

def test_state_refusals_and_their_replays_do_not_raise_day(w):
    ok(w.advise("A1", day=0), 201)
    ok(w.flag("A1", 0))
    ok(w.release("libz", "1.0.0", 2), 201)
    refusals = [
        (w.ops, "/tokens", {"team_id": "t9", "token": "n1", "day": 9}, 404, "not_found"),
        (w.ops, "/tokens", {"team_id": "t1", "token": h.T2, "day": 9}, 409, "token_taken"),
        (w.feed, "/advisories", {"advisory_id": "A1", "package": "libz",
                                 "ranges": [{"introduced": None, "fixed": None}],
                                 "severity": 1, "likelihood": 1, "day": 9}, 409,
         "already_exists"),
        (w.feed, "/advisories/A1/exploited", {"day": 9}, 409, "already_exploited"),
    ]
    keys = []
    for caller, path, body, status, code in refusals:
        k = h.new_key()
        keys.append(k)
        err(caller.post(path, body, key=k), status, code)
        assert w.summary()["day"] == 2, f"{path} {code} raised the day"
    for (caller, path, body, status, code), k in zip(refusals, keys):
        err(caller.post(path, body, key=k), status, code)
    assert w.summary()["day"] == 2
    ok(w.release("libz", "1.1.0", 3), 201)              # 3 < 9 is still accepted


# gap 5: the middle token of two rotations is unknown (L082) ---------------------------

def test_middle_token_after_two_rotations_is_401(w):
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-b", "day": 0}))
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-c", "day": 0}))
    err(w.client("t1-b").get("/deployments/d1"), 401, "unauthenticated")
    err(w.t1.get("/deployments/d1"), 401, "unauthenticated")
    ok(w.client("t1-c").get("/deployments/d1"))


# gap 6 / D16: token_taken history ends at a reset --------------------------------------

def test_d16_rotated_token_reusable_after_reset(w):
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "pre-reset", "day": 0}))
    ok(w.ops.post("/tokens", {"role": "scanner", "token": "pre-reset-s", "day": 0}))
    ok(h.reset(h.STANDARD), 204)
    ok(w.ops.post("/tokens", {"team_id": "t2", "token": "pre-reset", "day": 0}))
    ok(w.ops.post("/tokens", {"role": "feed", "token": "pre-reset-s", "day": 0}))
    ok(w.client("pre-reset").get("/deployments/d2"))


def test_d16_import_replaces_token_history(w):
    doc = export()                                     # fresh standard state, no rotations
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "after-export", "day": 0}))
    assert import_(doc).status_code == 204
    ok(w.ops.post("/tokens", {"team_id": "t2", "token": "after-export", "day": 0}))


# gap 7: a caller's key still replays after other callers used it (L171) ---------------

def test_feed_key_replays_after_other_callers_used_it(w):
    k = h.new_key()
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    r1 = w.feed.post("/releases", body, key=k)
    ok(r1, 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}, key=k))
    ok(w.plan(0, 1, key=k), 201)
    r2 = w.feed.post("/releases", body, key=k)
    assert (r2.status_code, r2.json()) == (201, r1.json())
    err(w.feed.post("/releases", {**body, "version": "1.0.1"}, key=k), 409,
        "idempotency_key_reuse")


# gap 8: an import replaces the importer's day and keys (L183) ---------------------------

def test_import_replaces_higher_day_and_keys(w):
    ok(w.release("libz", "1.0.0", 3), 201)
    ok(w.release("libz", "1.1.0", 8), 201)
    doc = export()                                     # highest day 8
    ok(h.reset(h.STANDARD), 204)
    k = h.new_key()
    ok(w.release("libq", "1.0.0", 50, key=k), 201)
    assert w.summary()["day"] == 50
    assert import_(doc).status_code == 204
    assert w.summary()["day"] == 8
    ok(w.release("libz", "1.2.0", 8), 201)             # day 8 is not stale
    ok(w.release("libq", "2.0.0", 8, key=k), 201)      # the pre-import key is gone
    err(w.scan("d1", 8, {"libq": "1.0.0"}), 409, "unknown_release")   # libq 1.0.0 is gone


# gaps 9-11: continuity versus reopening (L131-L133, D4, D8) ----------------------------

def test_continuity_across_two_ranges_of_one_advisory(w):
    w.ok_release("libz", "1.0.0", "1.5.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"},
                              {"introduced": "1.5.0", "fixed": "2.0.0"}], severity=50), 201)
    ok(w.scan("d1", 1, {"libz": "1.0.0"}))
    ok(w.scan("d1", 3, {"libz": "1.5.0"}))
    ex = w.exposures()
    assert [(e["opened_day"], e["fix_by"], e["version"]) for e in ex] == [(1, 91, "1.5.0")]


def test_close_and_reopen_same_day_is_new_exposure(w):
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1", severity=95), 201)
    ok(w.scan("d1", 1, {"libz": "1.0.0"}))
    assert [(e["opened_day"], e["fix_by"]) for e in w.exposures()] == [(1, 8)]
    ok(w.scan("d1", 4, {"libz": "2.0.0"}))
    ok(w.scan("d1", 4, {"libz": "1.0.0"}))
    assert [(e["opened_day"], e["fix_by"]) for e in w.exposures()] == [(4, 11)]


def test_publication_opened_exposure_keeps_day_across_rescan(w):
    w.ok_release("libz", "1.0.0", "1.5.0")
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    ok(w.advise("A1", severity=75, day=6), 201)
    ok(w.scan("d1", 9, {"libz": "1.5.0"}))
    ex = w.exposures()
    assert [(e["opened_day"], e["fix_by"], e["version"]) for e in ex] == [(6, 36, "1.5.0")]

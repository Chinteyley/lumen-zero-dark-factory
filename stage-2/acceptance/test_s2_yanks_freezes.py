"""Stage 2 yanks (L260-L267, D21, D23) and freezes (L270-L275, D22): contract, check order,
retries, durability. Plan effects are in test_s2_plans.py."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok


def same(r1, r2):
    assert (r1.status_code, r1.json()) == (r2.status_code, r2.json()), \
        f"{h.describe(r1)} / {h.describe(r2)}"


# --- yanks ------------------------------------------------------------------------------

def test_yank_answer_names_the_release_as_released(w):              # L260, L261
    ok(w.release("libz", "2.0", eco="heron"), 201)
    y = ok(w.yank("libz", "2.0.0", 9, eco="heron"))
    assert y == {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 9}}
    ok(w.release("libz", "1.0-0", 9, eco="crane"), 201)
    assert ok(w.yank("libz", "0:1.0", 9, eco="crane"))["yank"]["version"] == "1.0-0"
    ok(w.release("libz", "1.0.0+b7", 9, eco="wren"), 201)
    assert ok(w.yank("libz", "1.0.0", 9, eco="wren"))["yank"]["version"] == "1.0.0+b7"
    ok(w.release("libz", "1.0.0", 9), 201)
    assert ok(w.yank("libz", "1.0.0", 9)) == {
        "yank": {"ecosystem": "plain", "package": "libz", "version": "1.0.0", "day": 9}}
    assert w.summary()["day"] == 9                       # a 200 raises the day (L033)


def test_yank_unknown_release(w):                                    # L262, L204
    err(w.yank("libz", "1.0.0"), 409, "unknown_release")
    ok(w.release("libz", "1.0.0", eco="wren"), 201)
    err(w.yank("libz", "1.0.0"), 409, "unknown_release")               # plain libz
    err(w.yank("libz", "1.0.0", eco="crane"), 409, "unknown_release")
    err(w.yank("libz", "1.0.1", eco="wren"), 409, "unknown_release")
    err(w.yank("libq", "1.0.0", eco="wren"), 409, "unknown_release")
    err(w.yank("libz", "1.0.0-rc.1", eco="wren"), 409, "unknown_release")


def test_yank_already_yanked_in_any_spelling(w):                     # L263, D21
    ok(w.release("libz", "2.0", eco="heron"), 201)
    ok(w.yank("libz", "2.0", 1, eco="heron"))
    for v in ["2.0", "2.0.0", "0!2", "2.0.0.0.0"]:
        err(w.yank("libz", v, 1, eco="heron"), 409, "already_yanked")
    # a refusal does not raise the day
    err(w.yank("libz", "2.0", 5, eco="heron"), 409, "already_yanked")
    assert w.summary()["day"] == 1
    # unknown_release before already_yanked? only one applies; other version still yankable
    ok(w.release("libz", "2.1", 1, eco="heron"), 201)
    ok(w.yank("libz", "2.1", 1, eco="heron"))


def test_yank_permissions(w):                                        # L267
    ok(w.release("libz", "1.0.0"), 201)
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    for caller in (w.scanner, w.ops, w.t1, w.t2):
        err(caller.post("/yanks", body), 403, "forbidden")
    err(w.anon.post("/yanks", body), 401, "unauthenticated")
    err(w.client("nope").post("/yanks", body), 401, "unauthenticated")
    # 403 comes before a body error
    err(w.ops.post("/yanks", {"bad": 1}), 403, "forbidden")
    err(w.anon.post("/yanks", {"bad": 1}), 401, "unauthenticated")


@pytest.mark.parametrize("body", [
    {}, {"package": "libz", "version": "1.0.0"}, {"package": "libz", "day": 0},
    {"version": "1.0.0", "day": 0}, {"package": "libz", "version": "1.0.0", "day": -1},
    {"package": "libz", "version": "1.0.0", "day": True},
    {"package": "libz", "version": "1.0.0", "day": 1.5},
    {"package": "libz", "version": "1.0.0", "day": "0"},
    {"package": "libz", "version": "1.0.0", "day": 0, "extra": 1},
    {"package": "libz", "version": "1.0.0", "day": 0, "ecosystem": None},
    {"package": "LIBZ", "version": "1.0.0", "day": 0},
    {"package": "libz", "version": "1.0", "day": 0},
    {"package": "libz", "version": 1, "day": 0},
    {"package": "libz", "version": "2.0", "day": 0, "ecosystem": "wren"},
    {"package": "libz", "version": "1.0.0-rc.1", "day": 0, "ecosystem": "heron"},
])
def test_yank_body_422(w, body):                                    # L267, L052, L053, D23
    ok(w.release("libz", "1.0.0"), 201)
    err(w.feed.post("/yanks", body), 422, "validation_failed")


def test_yank_malformed_body_422(w):                                 # L052, D15
    for content in [b"", b"{", b"[]", b"null", b'"x"']:
        err(w.feed.post("/yanks", content=content), 422, "validation_failed")


def test_yank_check_order(w):                                        # D23, L055
    ok(w.release("libz", "1.0.0", 5), 201)
    # body before stale; stale before unknown_release; stale before already_yanked
    err(w.yank("libz", "1.0", 0), 422, "validation_failed")
    err(w.yank("libq", "1.0.0", 0), 409, "stale_time")
    ok(w.yank("libz", "1.0.0", 5))
    err(w.yank("libz", "1.0.0", 0), 409, "stale_time")
    err(w.yank("libz", "1.0.0", 5), 409, "already_yanked")
    # missing key is 422 before stale (L170, L264)
    err(w.yank("libz", "1.0.0", 0, key=None), 422, "validation_failed")
    err(w.yank("libz", "1.0.0", 0, key=""), 422, "validation_failed")
    err(w.yank("libz", "1.0.0", 0, key="k" * 201), 422, "validation_failed")


def test_yank_retries(w):                                            # L264, L172-L175
    ok(w.release("libz", "2.0", eco="heron"), 201)
    k = h.new_key()
    r1 = w.yank("libz", "2.0.0", 3, eco="heron", key=k)
    ok(r1)
    # repeat: same answer, nothing changes, even after a later day (L175)
    ok(w.release("libz", "3.0", 7, eco="heron"), 201)
    same(r1, w.yank("libz", "2.0.0", 3, eco="heron", key=k))
    assert w.summary()["day"] == 7
    # same key, other body / other path
    err(w.yank("libz", "2.0", 3, eco="heron", key=k), 409, "idempotency_key_reuse")
    err(w.feed.post("/releases", {"package": "libz", "version": "2.0.0", "day": 7}, key=k),
        409, "idempotency_key_reuse")
    # a stored refusal is replayed even after the state changed
    k2 = h.new_key()
    r2 = w.yank("libz", "4.0", 7, eco="heron", key=k2)
    err(r2, 409, "unknown_release")
    ok(w.release("libz", "4.0", 7, eco="heron"), 201)
    same(r2, w.yank("libz", "4.0", 7, eco="heron", key=k2))
    # the 409 already_yanked refusal is stored too
    k3 = h.new_key()
    r3 = w.yank("libz", "2.0", 7, eco="heron", key=k3)
    err(r3, 409, "already_yanked")
    same(r3, w.yank("libz", "2.0", 7, eco="heron", key=k3))
    # keys are per caller: the scanner may use the feed's key for its own request
    ok(w.scan("d1", 7, {("heron", "libz"): "2.0"}, key=k))


def test_scan_may_report_a_yanked_release(w):                        # L266
    ok(w.release("libz", "1.0", eco="crane"), 201)
    ok(w.yank("libz", "1.0", 1, eco="crane"))
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": "2.0"}], eco="crane", day=1),
       201)
    dep = ok(w.scan("d1", 2, {("crane", "libz"): "1.0-0"}))["deployment"]
    assert dep["packages"] == [{"ecosystem": "crane", "package": "libz", "version": "1.0-0"}]
    assert [(e["deployment_id"], e["version"]) for e in w.exposures()] == [("d1", "1.0-0")]


# --- freezes ----------------------------------------------------------------------------

def test_freeze_created_by_ops_and_own_team(w):                     # L270, L271
    r = ok(w.freeze("d1", 12, 15, 10), 201)
    assert r == {"freeze": {"deployment_id": "d1", "from": 12, "until": 15, "day": 10}}
    assert w.summary()["day"] == 10
    r = ok(w.freeze("d3", 10, 10, 10, caller=w.t1), 201)       # from == day, until == from
    assert r == {"freeze": {"deployment_id": "d3", "from": 10, "until": 10, "day": 10}}
    ok(w.freeze("d2", 11, 20, 11, caller=w.t2), 201)
    ok(w.freeze("d2", 11, 20, 11), 201)                        # overlapping freezes accepted
    ok(w.freeze("d10", 1000000, 2000000, 11), 201)


def test_freeze_unknown_or_foreign_deployment_404(w):                # L272
    err(w.freeze("nope", 1, 2, 0), 404, "not_found")
    err(w.freeze("d2", 1, 2, 0, caller=w.t1), 404, "not_found")
    err(w.freeze("d1", 1, 2, 0, caller=w.t2), 404, "not_found")
    assert w.summary()["day"] == 0


def test_freeze_permissions(w):                                      # L270, L272
    body = {"deployment_id": "d1", "from": 1, "until": 2, "day": 0}
    err(w.feed.post("/freezes", body), 403, "forbidden")
    err(w.scanner.post("/freezes", body), 403, "forbidden")
    err(w.anon.post("/freezes", body), 401, "unauthenticated")
    err(w.client("x").post("/freezes", body), 401, "unauthenticated")
    err(w.feed.post("/freezes", {}), 403, "forbidden")


@pytest.mark.parametrize("body", [
    {}, {"deployment_id": "d1", "from": 1, "until": 2},
    {"deployment_id": "d1", "from": 1, "day": 0}, {"deployment_id": "d1", "until": 2, "day": 0},
    {"from": 1, "until": 2, "day": 0},
    {"deployment_id": "d1", "from": 4, "until": 6, "day": 5},          # from < day
    {"deployment_id": "d1", "from": 6, "until": 5, "day": 5},          # until < from
    {"deployment_id": "d1", "from": -1, "until": 2, "day": 0},
    {"deployment_id": "d1", "from": 1, "until": 2, "day": -1},
    {"deployment_id": "d1", "from": True, "until": 2, "day": 0},
    {"deployment_id": "d1", "from": 1, "until": 2.0, "day": 0},
    {"deployment_id": "d1", "from": "1", "until": 2, "day": 0},
    {"deployment_id": "d1", "from": None, "until": 2, "day": 0},
    {"deployment_id": "d1", "from": 1, "until": 2, "day": 0, "extra": 0},
    {"deployment_id": "bad id", "from": 1, "until": 2, "day": 0},
    {"deployment_id": "", "from": 1, "until": 2, "day": 0},
    {"deployment_id": 1, "from": 1, "until": 2, "day": 0},
    {"deployment_id": "d" * 65, "from": 1, "until": 2, "day": 0},
])
def test_freeze_body_422(w, body):                                  # L271, L052, L053, D22
    err(w.ops.post("/freezes", body), 422, "validation_failed")
    err(w.t1.post("/freezes", body), 422, "validation_failed")


def test_freeze_check_order(w):                                      # D22, L055
    ok(w.release("libz", "1.0.0", 5), 201)
    # body (422) before 404: unknown deployment with a bad body
    err(w.freeze("nope", 3, 2, 5), 422, "validation_failed")
    err(w.freeze("d2", 3, 2, 5, caller=w.t1), 422, "validation_failed")
    # stale_time before 404 (the deployment is in the body: a state check)
    err(w.freeze("nope", 1, 2, 1), 409, "stale_time")
    err(w.freeze("d2", 1, 2, 1, caller=w.t1), 409, "stale_time")
    # missing key before stale and before 404
    err(w.freeze("nope", 1, 2, 1, key=None), 422, "validation_failed")
    err(w.freeze("d1", 1, 2, 1, key=None), 422, "validation_failed")
    # the 404 refusal is stored and replayed (after the key stage, D6)
    k = h.new_key()
    r = w.freeze("nope", 5, 6, 5, key=k)
    err(r, 404, "not_found")
    same(r, w.freeze("nope", 5, 6, 5, key=k))


def test_freeze_retries(w):                                          # L273, L172-L175
    k = h.new_key()
    r1 = w.freeze("d1", 3, 4, 3, key=k)
    ok(r1, 201)
    ok(w.release("libz", "1.0.0", 9), 201)
    same(r1, w.freeze("d1", 3, 4, 3, key=k))                   # before stale_time (L175)
    err(w.freeze("d1", 9, 10, 9, key=k), 409, "idempotency_key_reuse")
    # keys are per caller: t1 may use the same key for its own freeze
    rt = w.freeze("d3", 9, 9, 9, key=k, caller=w.t1)
    ok(rt, 201)
    # the same team after a new token keeps its keys (L171)
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-new", "day": 9}))
    t1new = w.client("t1-new")
    same(rt, t1new.post("/freezes", {"deployment_id": "d3", "from": 9, "until": 9, "day": 9},
                        key=k))
    err(t1new.post("/freezes", {"deployment_id": "d3", "from": 9, "until": 10, "day": 9},
                   key=k), 409, "idempotency_key_reuse")
    # stale_time is stored too
    k2 = h.new_key()
    r2 = w.freeze("d1", 1, 2, 1, key=k2)
    err(r2, 409, "stale_time")
    same(r2, w.freeze("d1", 1, 2, 1, key=k2))


# --- durability ---------------------------------------------------------------------------

@pytest.mark.restart
def test_yanks_and_freezes_survive_sigkill(w, needs_restart):        # L029, L176, L265, L275
    ok(w.release("libz", "1.0", eco="heron"), 201)
    ok(w.release("libz", "2.0", eco="heron"), 201)
    ok(w.release("libz", "3.0", eco="heron"), 201)
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": "2.0"}], severity=90,
                eco="heron"), 201)
    ok(w.scan("d3", 0, {("heron", "libz"): "1.0"}))
    ok(w.scan("d1", 0, {("heron", "libz"): "1.0"}))
    ky, kf = h.new_key(), h.new_key()
    ry = w.yank("libz", "2.0", 1, eco="heron", key=ky)
    ok(ry)
    rf = w.freeze("d3", 7, 8, 1, key=kf)
    ok(rf, 201)
    h.restart_service()
    same(ry, w.yank("libz", "2.0", 1, eco="heron", key=ky))
    same(rf, w.freeze("d3", 7, 8, 1, key=kf))
    err(w.yank("libz", "2.0.0", 1, eco="heron"), 409, "already_yanked")
    p = ok(w.plan(7, 5), 201)["plan"]          # d1 (Sun) yes, d3 frozen
    assert p["upgrades"] == [{"deployment_id": "d1", "ecosystem": "heron", "package": "libz",
                              "version": "3.0"}]

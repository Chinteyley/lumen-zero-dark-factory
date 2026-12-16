"""§12 retries: L170–L177 (D6, D7)."""
from __future__ import annotations

import json

import pytest

import helpers as h
from helpers import err, ok


def same(r1, r2):
    assert r1.status_code == r2.status_code, (h.describe(r1), h.describe(r2))
    assert r1.json() == r2.json(), (h.describe(r1), h.describe(r2))


def seven(w):
    """One valid request per keyed endpoint: (caller, path, body)."""
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("A0"), 201)
    return [
        (w.feed, "/releases", {"package": "libz", "version": "1.1.0", "day": 1}),
        (w.feed, "/advisories", {"advisory_id": "A1", "package": "libz",
                                 "ranges": [{"introduced": None, "fixed": None}],
                                 "severity": 10, "likelihood": 5, "day": 1}),
        (w.feed, "/advisories/A0/exploited", {"day": 1}),
        (w.scanner, "/deployments/d1/scans",
         {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]}),
        (w.ops, "/deployments/d1/changes", {"day": 1, "criticality": 4}),
        (w.ops, "/tokens", {"team_id": "t2", "token": "t2-rot", "day": 1}),
        (w.ops, "/plans", {"day": 1, "slots": 2}),
    ]


@pytest.mark.parametrize("key", [None, "", "x" * 201])
def test_key_required_and_bounded(w, key):                            # L170
    for caller, path, body in seven(w):
        err(caller.post(path, body, key=key), 422, "validation_failed")


def test_key_length_bounds_ok(w):                                     # L170
    calls = seven(w)
    for i, (caller, path, body) in enumerate(calls):
        k = (str(i) + "k" * 199) if i % 2 else str(i)
        assert 1 <= len(k) <= 200
        r = caller.post(path, body, key=k)
        assert r.status_code in (200, 201), h.describe(r)


def test_replay_returns_first_response_and_no_second_effect(w):       # L172
    for caller, path, body in seven(w):
        k = h.new_key()
        r1 = caller.post(path, body, key=k)
        assert r1.status_code in (200, 201), h.describe(r1)
        r2 = caller.post(path, body, key=k)
        same(r1, r2)
    # no second effect: the release exists once, the advisory once, the plan once
    err(w.release("libz", "1.1.0", 1), 409, "already_released")
    err(w.advise("A1", day=1), 409, "already_exists")
    err(w.flag("A0", 1), 409, "already_exploited")
    err(w.plan(1, 2), 409, "already_planned")


def test_replay_of_scan_does_not_undo_later_scan(w):                  # L172, L001
    w.ok_release("libz", "1.0.0", "2.0.0")
    k = h.new_key()
    r1 = w.scan("d1", 1, {"libz": "1.0.0"}, key=k)
    ok(r1)
    ok(w.scan("d1", 2, {"libz": "2.0.0"}))
    r2 = w.scan("d1", 1, {"libz": "1.0.0"}, key=k)
    same(r1, r2)
    assert w.deployment("d1")["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "2.0.0"}]
    assert w.deployment("d1")["last_scan_day"] == 2


def test_replay_of_change_does_not_reapply(w):                        # L172
    k = h.new_key()
    r1 = w.ops.post("/deployments/d1/changes", {"day": 1, "criticality": 4}, key=k)
    ok(r1)
    ok(w.change("d1", 2, criticality=2))
    same(r1, w.ops.post("/deployments/d1/changes", {"day": 1, "criticality": 4}, key=k))
    assert w.deployment("d1")["criticality"] == 2


def test_replay_of_token_does_not_rotate_again(w):                    # L172
    k = h.new_key()
    body = {"team_id": "t1", "token": "t1-x", "day": 0}
    r1 = w.ops.post("/tokens", body, key=k)
    ok(r1)
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-y", "day": 0}))
    same(r1, w.ops.post("/tokens", body, key=k))
    err(w.client("t1-x").get("/deployments/d1"), 401, "unauthenticated")
    ok(w.client("t1-y").get("/deployments/d1"))


def test_replay_of_plan_returns_same_plan(w):                         # L172
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1"), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    k = h.new_key()
    r1 = w.plan(0, 3, key=k)
    ok(r1, 201)
    ok(w.scan("d3", 0, {"libz": "2.0.0"}))                         # state moved on
    same(r1, w.plan(0, 3, key=k))


def test_replay_of_refusals(w):                                       # L173 (D6)
    # state refusal: replays even after the state changed
    k = h.new_key()
    r1 = w.scan("d1", 0, {"libz": "1.0.0"}, key=k)
    err(r1, 409, "unknown_release")
    ok(w.release("libz", "1.0.0"), 201)
    same(r1, w.scan("d1", 0, {"libz": "1.0.0"}, key=k))
    assert w.deployment("d1")["packages"] == []
    # duplicate refusal
    k = h.new_key()
    r1 = w.release("libz", "1.0.0", 0, key=k)
    err(r1, 409, "already_released")
    same(r1, w.release("libz", "1.0.0", 0, key=k))
    # stale refusal replays as stale even if it would be... still stale
    ok(w.release("libz", "1.1.0", 5), 201)
    k = h.new_key()
    r1 = w.release("libz", "1.2.0", 3, key=k)
    err(r1, 409, "stale_time")
    same(r1, w.release("libz", "1.2.0", 3, key=k))
    # already_planned refusal replays as the refusal, not as the plan
    ok(w.plan(5, 1), 201)
    k = h.new_key()
    r1 = w.plan(5, 1, key=k)
    err(r1, 409, "already_planned")
    same(r1, w.plan(5, 1, key=k))


def test_path_404_not_stored(w):                                       # L173
    ok(w.advise("A1", day=0), 201)
    k = h.new_key()
    r1 = w.flag("nope", 0, key=k)
    err(r1, 404, "not_found")
    # D6: path 404 is not stored -> same key with another path body is not a reuse
    ok(w.flag("A1", 0, key=k), 200)


def test_body_422_not_stored(w):                                      # L173 (D6)
    k = h.new_key()
    err(w.feed.post("/releases", {"package": "libz", "version": "1.0", "day": 0}, key=k),
        422, "validation_failed")
    ok(w.release("libz", "1.0.0", 0, key=k), 201)


def test_auth_failures_not_stored(w):                                 # L173 (D6)
    k = h.new_key()
    err(w.feed.post("/releases", {"package": "libz", "version": "1.0.0", "day": 0},
                    key=k, token="nope"), 401, "unauthenticated")
    err(w.feed.post("/plans", {"day": 0, "slots": 1}, key=k), 403, "forbidden")
    ok(w.release("libz", "1.0.0", 0, key=k), 201)


def test_key_reuse_different_body_or_path(w):                         # L174
    k = h.new_key()
    ok(w.release("libz", "1.0.0", 0, key=k), 201)
    err(w.release("libz", "1.0.1", 0, key=k), 409, "idempotency_key_reuse")
    err(w.release("libz", "1.0.0", 1, key=k), 409, "idempotency_key_reuse")
    err(w.advise("A1", key=k), 409, "idempotency_key_reuse")              # other path
    ok(w.advise("A1"), 201)
    err(w.flag("A1", 0, key=k), 409, "idempotency_key_reuse")             # other path
    # the reuse refusal changed nothing
    ok(w.release("libz", "1.0.1", 0), 201)
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["exploited_day"] is None


def test_key_reuse_across_deployment_paths(w):                        # L174
    k = h.new_key()
    ok(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": []}, key=k))
    err(w.scanner.post("/deployments/d2/scans", {"day": 0, "packages": []}, key=k),
        409, "idempotency_key_reuse")
    assert w.deployment("d2")["last_scan_day"] is None


def test_same_body_means_same_json_value(w):                          # L172 (D7)
    k = h.new_key()
    r1 = w.feed.post("/releases", content='{"package":"libz","version":"1.0.0","day":0}',
                     key=k)
    ok(r1, 201)
    r2 = w.feed.post("/releases",
                     content='{ "day" : 0 ,\n "version": "1.0.0", "package": "libz" }', key=k)
    same(r1, r2)


def test_replay_before_stale(w):                                      # L175
    k = h.new_key()
    r1 = w.release("libz", "1.0.0", 2, key=k)
    ok(r1, 201)
    ok(w.release("libz", "1.1.0", 9), 201)
    same(r1, w.release("libz", "1.0.0", 2, key=k))
    assert w.summary()["day"] == 9


def test_keys_scoped_to_caller(w):                                    # L171
    k = h.new_key()
    ok(w.release("libz", "1.0.0", 0, key=k), 201)
    # the same key from another caller is a different key space
    ok(w.scan("d1", 0, {"libz": "1.0.0"}, key=k))
    ok(w.plan(0, 1, key=k), 201)
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-q", "day": 0}, key=h.new_key()))


def test_keys_survive_token_rotation(w):                              # L171
    k = h.new_key()
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    r1 = w.feed.post("/releases", body, key=k)
    ok(r1, 201)
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-new", "day": 0}))
    feed2 = w.client("feed-new")
    same(r1, feed2.post("/releases", body, key=k))
    err(feed2.post("/releases", {**body, "version": "1.0.1"}, key=k), 409,
        "idempotency_key_reuse")
    # scanner keys after rotation
    k2 = h.new_key()
    r1 = w.scan("d1", 0, {"libz": "1.0.0"}, key=k2)
    ok(r1)
    ok(w.ops.post("/tokens", {"role": "scanner", "token": "scan-new", "day": 0}))
    scan2 = w.client("scan-new")
    same(r1, scan2.post("/deployments/d1/scans",
                        {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]},
                        key=k2))


def test_token_rotation_replay_by_ops_uses_ops_keys(w):               # L171
    k = h.new_key()
    r1 = w.ops.post("/tokens", {"team_id": "t1", "token": "a1", "day": 0}, key=k)
    ok(r1)
    same(r1, w.ops.post("/tokens", {"team_id": "t1", "token": "a1", "day": 0}, key=k))
    # without the key the same body is a fresh request -> token_taken
    err(w.ops.post("/tokens", {"team_id": "t1", "token": "a1", "day": 0}), 409, "token_taken")

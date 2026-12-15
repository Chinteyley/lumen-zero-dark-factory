"""Concurrency (L010, L025, L177) and durability across SIGKILL restarts (L024, L028, L029,
L176). Durability checks need RESTART_CMD (run.sh sets it)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

import helpers as h
from helpers import err, ok

N = 50


def fan(fn, items):
    with ThreadPoolExecutor(max_workers=N) as pool:
        return list(pool.map(fn, items))


def raw_post(token, path, body, key):
    with httpx.Client(base_url=h.BASE_URL, timeout=h.TIMEOUT) as c:
        return c.post(path, json=body, headers={"Authorization": f"Bearer {token}",
                                                "Idempotency-Key": key})


def raw_get(token, path, params=None):
    with httpx.Client(base_url=h.BASE_URL, timeout=h.TIMEOUT) as c:
        return c.get(path, params=params, headers={"Authorization": f"Bearer {token}"})


def test_50_concurrent_distinct_releases(w):                          # L025
    rs = fan(lambda i: raw_post(h.FEED, "/releases",
                                {"package": "libz", "version": f"1.{i}.0", "day": 0},
                                h.new_key()), range(N))
    assert all(r.status_code == 201 for r in rs), [h.describe(r) for r in rs
                                                   if r.status_code != 201][:3]
    for i in range(N):
        err(w.release("libz", f"1.{i}.0", 0), 409, "already_released")


def test_50_concurrent_identical_key_one_effect(w):                   # L177
    body = {"advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": None, "fixed": None}], "severity": 50,
            "likelihood": 1, "day": 0}
    k = h.new_key()
    rs = fan(lambda _: raw_post(h.FEED, "/advisories", body, k), range(N))
    assert {r.status_code for r in rs} == {201}, {r.status_code for r in rs}
    assert len({h.canonical(r.json()) for r in rs}) == 1
    err(w.advise("A1"), 409, "already_exists")


def test_concurrent_identical_key_scans_and_plans(w):                 # L177
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1"), 201)
    k = h.new_key()
    body = {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]}
    rs = fan(lambda _: raw_post(h.SCANNER, "/deployments/d3/scans", body, k), range(N))
    assert {r.status_code for r in rs} == {200}
    assert len({h.canonical(r.json()) for r in rs}) == 1
    k = h.new_key()
    rs = fan(lambda _: raw_post(h.OPS, "/plans", {"day": 0, "slots": 3}, k), range(N))
    assert {r.status_code for r in rs} == {201}
    assert len({h.canonical(r.json()) for r in rs}) == 1


def test_concurrent_plans_same_day_one_wins(w):                       # L153, L010
    rs = fan(lambda _: raw_post(h.OPS, "/plans", {"day": 3, "slots": 1}, h.new_key()),
             range(N))
    codes = sorted(r.status_code for r in rs)
    assert codes.count(201) == 1 and codes.count(409) == N - 1, codes
    assert all(r.json()["error"]["code"] == "already_planned" for r in rs
               if r.status_code == 409)


def test_concurrent_mixed_days_stale_consistency(w):                  # L032, L033, L010
    rs = fan(lambda i: raw_post(h.FEED, "/releases",
                                {"package": "libz", "version": f"2.{i}.0", "day": i},
                                h.new_key()), range(N))
    accepted = [i for i, r in enumerate(rs) if r.status_code == 201]
    stale = [i for i, r in enumerate(rs) if r.status_code == 409]
    assert len(accepted) + len(stale) == N, [h.describe(r) for r in rs][:3]
    assert all(rs[i].json()["error"]["code"] == "stale_time" for i in stale)
    assert all(i < max(accepted) for i in stale)
    assert w.summary()["day"] == max(accepted) == N - 1
    for i in stale:          # a refused stale release really did not happen
        r = w.release("libz", f"2.{i}.0", N - 1)
        ok(r, 201)


def test_concurrent_token_rotation_one_survivor(w):                   # L082, L010
    rs = fan(lambda i: raw_post(h.OPS, "/tokens", {"team_id": "t1", "token": f"rot-{i}",
                                                   "day": 0}, h.new_key()), range(N))
    assert all(r.status_code == 200 for r in rs)
    alive = [i for i in range(N)
             if raw_get(f"rot-{i}", "/deployments/d1").status_code == 200]
    assert len(alive) == 1, alive
    assert raw_get(h.T1, "/deployments/d1").status_code == 401


def test_concurrent_reads_during_writes(w):                           # L025
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("A1"), 201)

    def job(i):
        if i % 2:
            return raw_post(h.SCANNER, f"/deployments/{['d1', 'd2', 'd3', 'd10'][(i // 2) % 4]}/scans",
                            {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]},
                            h.new_key())
        return raw_get(h.OPS, "/summary" if i % 4 else "/exposures")
    rs = fan(job, range(N))
    assert all(r.status_code == 200 for r in rs), [h.describe(r) for r in rs
                                                   if r.status_code != 200][:3]
    assert w.summary()["open_exposures"] == 4


# --- durability --------------------------------------------------------------------------

@pytest.mark.restart
def test_everything_answered_survives_sigkill(w, needs_restart):      # L028, L029, L176
    w.ok_release("libz", "1.0.0", "2.0.0")
    ka = h.new_key()
    ra = w.advise("A1", severity=95, day=1, key=ka)
    ok(ra, 201)
    ok(w.scan("d1", 2, {"libz": "1.0.0"}))
    ok(w.flag("A1", 3))
    ok(w.change("d1", 3, criticality=4))
    kp = h.new_key()
    rp = w.plan(7, 1, key=kp)
    ok(rp, 201)
    kr = h.new_key()
    rr = w.release("libz", "1.0.0", 7, key=kr)          # refusal, stored
    err(rr, 409, "already_released")
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-k", "day": 8}))
    before = {"d1": w.deployment("d1"), "ex": w.exposures(), "sum": w.summary(),
              "adv": ok(w.ops.get("/advisories/A1"))}
    # the very last write before the kill
    kl = h.new_key()
    rl = w.release("libz", "3.0.0", 8, key=kl)
    ok(rl, 201)
    h.restart_service()
    assert w.deployment("d1") == before["d1"]
    assert w.exposures() == before["ex"]
    assert w.summary() == before["sum"]
    assert ok(w.ops.get("/advisories/A1")) == before["adv"]
    err(w.release("libz", "3.0.0", 8), 409, "already_released")              # last write kept
    for path, body, key, first, caller in (
        ("/advisories", {"advisory_id": "A1", "package": "libz",
                         "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
                         "severity": 95, "likelihood": 100, "day": 1}, ka, ra, w.feed),
        ("/plans", {"day": 7, "slots": 1}, kp, rp, w.ops),
        ("/releases", {"package": "libz", "version": "1.0.0", "day": 7}, kr, rr, w.feed),
        ("/releases", {"package": "libz", "version": "3.0.0", "day": 8}, kl, rl, w.feed),
    ):
        r = caller.post(path, body, key=key)
        assert (r.status_code, r.json()) == (first.status_code, first.json()), h.describe(r)
    err(w.release("libz", "4.0.0", 7), 409, "stale_time")
    ok(w.ops.post("/plans", {"day": 8, "slots": 1}), 201)
    err(w.ops.post("/plans", {"day": 8, "slots": 1}), 409, "already_planned")
    err(w.t1.get("/deployments/d1"), 401, "unauthenticated")
    ok(w.client("t1-k").get("/deployments/d1"))
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.T1, "day": 8}), 409, "token_taken")


@pytest.mark.restart
def test_writes_under_load_then_kill(w, needs_restart):               # L029
    acked = []

    def job(i):
        r = raw_post(h.FEED, "/releases", {"package": "libz", "version": f"5.{i}.0", "day": 0},
                     h.new_key())
        return i, r.status_code

    for i, code in fan(job, range(N)):
        if code == 201:
            acked.append(i)
    h.restart_service()
    for i in acked:
        err(w.release("libz", f"5.{i}.0", 0), 409, "already_released")


@pytest.mark.restart
def test_restart_twice_and_reset_durable(w, needs_restart):           # L028, L056
    ok(w.release("libz", "1.0.0", 3), 201)
    h.restart_service()
    ok(h.reset(h.STANDARD), 204)
    h.restart_service()
    ok(w.release("libz", "1.0.0", 0), 201)               # the reset survived: day 0, empty

"""Stage 4 accepted risk (L560-L570, D42, D48), upgrades that fail (L575), and the starting
policy's change (L580, with ACCEPT_STARTING=1 against PLANNER_POLICY=starting)."""
from __future__ import annotations

import itertools
import os

import pytest

import helpers as h
from helpers import err, ok
from s4 import S4

R12 = [{"introduced": "1.0.0", "fixed": "2.0.0"}]
STARTING = os.environ.get("ACCEPT_STARTING") == "1"
_TICKS = itertools.count(1)


@pytest.fixture
def b(w):
    s = S4(w)
    for v in ("1.0.0", "1.2.0", "2.0.0", "3.0.0"):
        s.rel("libz", v)
    s.adv("A1", ranges=R12, severity=50, day=0)
    s.scan("d1", {"libz": "1.0.0"}, 0)          # t1, crit 3, windows [0]
    s.scan("d3", {"libz": "1.0.0"}, 0)          # t1, crit 1, every day
    s.scan("d2", {"libz": "1.0.0"}, 0)          # t2, crit 5
    return s


def bump(b, day):
    b.rel("tick", f"{next(_TICKS)}.0.0", day=day)


def row(rows, dep, adv="A1"):
    found = [r for r in rows if (r["deployment_id"], r["advisory_id"]) == (dep, adv)]
    return found[0] if found else None


def body(dep="d1", adv="A1", until=20, day=2, **extra):
    return {"deployment_id": dep, "advisory_id": adv, "until": until, "day": day, **extra}


# --- the request (L560-L564, D42) ----------------------------------------------------------

def test_acceptance_created(b):                                          # L560
    r = ok(b.w.ops.post("/acceptances", body(day=2, until=40)), 201)
    assert r == {"acceptance": {"deployment_id": "d1", "advisory_id": "A1", "from": 2,
                                "until": 40}}
    b.m.acceptance("d1", "A1", 40, 2)
    assert b.w.summary()["day"] == 2, "L564 raises the highest accepted day"
    b.compare_all()


def test_acceptance_until_equal_day(b):                                  # L561
    assert ok(b.w.accept("d1", "A1", 3, 3), 201)["acceptance"] == {
        "deployment_id": "d1", "advisory_id": "A1", "from": 3, "until": 3}


def test_acceptance_by_own_team(b):                                      # L560, L562
    ok(b.w.accept("d1", "A1", 9, 1, caller=b.w.t1), 201)
    err(b.w.accept("d2", "A1", 9, 1, caller=b.w.t1), 404, "not_found")
    ok(b.w.accept("d2", "A1", 9, 1, caller=b.w.t2), 201)
    err(b.w.accept("d1", "A1", 9, 1, caller=b.w.t2), 404, "not_found")


def test_acceptance_callers(b):                                          # L560, L070-L072
    err(b.w.anon.post("/acceptances", body()), 401, "unauthenticated")
    err(b.w.ops.post("/acceptances", body(), token="nobody"), 401, "unauthenticated")
    err(b.w.feed.post("/acceptances", body()), 403, "forbidden")
    err(b.w.scanner.post("/acceptances", body()), 403, "forbidden")
    assert b.w.exposures()[0]["accepted_until"] is None


def test_acceptance_unknown_deployment(b):                               # L562
    err(b.w.accept("d99", "A1", 9, 1), 404, "not_found")
    err(b.w.accept("d99", "nope", 9, 1), 404, "not_found")             # 404 before 409
    err(b.w.accept("d99", "A1", 9, 1, caller=b.w.t1), 404, "not_found")


def test_acceptance_not_exposed(b):                                      # L563
    err(b.w.accept("d10", "A1", 9, 1), 409, "not_exposed")             # runs nothing
    err(b.w.accept("d1", "nope", 9, 1), 409, "not_exposed")            # unknown advisory
    b.adv("A2", ranges=[{"introduced": "3.0.0", "fixed": None}], day=1)
    err(b.w.accept("d1", "A2", 9, 1), 409, "not_exposed")
    err(b.w.accept("d2", "nope", 9, 1, caller=b.w.t1), 404, "not_found")  # 404 first


def test_acceptance_needs_an_exposure_open_now(b):                       # L563, L537
    b.scan("d3", {"libz": "2.0.0"}, 3)
    err(b.w.accept("d3", "A1", 9, 3), 409, "not_exposed")
    # a late scan that opened an exposure in the past only, not now
    b.scan("d10", {"libz": "2.0.0"}, 5)
    b.scan("d10", {"libz": "1.0.0"}, 4)
    assert row(b.w.exposures(as_of=4), "d10")["opened_day"] == 4
    assert row(b.w.exposures(), "d10") is None
    err(b.w.accept("d10", "A1", 9, 5), 409, "not_exposed")
    # a late scan that opens one now
    b.scan("d10", {"libz": "1.0.0"}, 5)
    ok(b.w.accept("d10", "A1", 9, 5), 201)


def test_acceptance_withdrawn_not_exposed(b):                            # L563, L505
    b.withdraw("A1", 2)
    err(b.w.accept("d1", "A1", 9, 2), 409, "not_exposed")


BAD = [
    {"advisory_id": "A1", "until": 20, "day": 2},
    {"deployment_id": "d1", "until": 20, "day": 2},
    {"deployment_id": "d1", "advisory_id": "A1", "day": 2},
    {"deployment_id": "d1", "advisory_id": "A1", "until": 20},
    body(until=1, day=2),
    body(until=-1, day=0),
    body(until=20.0),
    body(until=True),
    body(until="20"),
    body(until=None),
    body(day=-1),
    body(day=2.0),
    body(day=False),
    body(dep=""),
    body(dep="a b"),
    body(dep="x" * 65),
    body(dep=5),
    body(adv=""),
    body(adv="A/1"),
    body(adv=None),
    body(**{"from": 2}),
    body(team_id="t1"),
    body(reason="ok"),
]


@pytest.mark.parametrize("bad", BAD)
def test_acceptance_body_422(b, bad):                                    # L561, L053, D42
    err(b.w.ops.post("/acceptances", bad), 422, "validation_failed")
    assert b.w.exposures()[0]["accepted_until"] is None


@pytest.mark.parametrize("content", [b"", b"[]", b"nope", b'{"day": 1'])
def test_acceptance_malformed_422(b, content):                           # L052
    err(b.w.ops.post("/acceptances", content=content), 422, "validation_failed")


def test_acceptance_check_order(b):                                      # D42, L055
    bump(b, 5)
    err(b.w.feed.post("/acceptances", body(until=1, day=2)), 403, "forbidden")
    err(b.w.ops.post("/acceptances", body(dep="d99", until=1, day=4)), 422,
        "validation_failed")                                         # body before stale
    err(b.w.accept("d99", "nope", 9, 4), 409, "stale_time")          # stale before 404
    err(b.w.accept("d1", "nope", 9, 4), 409, "stale_time")           # stale before 409
    err(b.w.accept("d2", "A1", 9, 4, caller=b.w.t1), 409, "stale_time")


def test_acceptance_idempotency(b):                                      # L564, L170-L175
    err(b.w.ops.post("/acceptances", body(), key=None), 422, "validation_failed")
    err(b.w.ops.post("/acceptances", body(), key="k" * 201), 422, "validation_failed")
    k = h.new_key()
    first = ok(b.w.accept("d3", "A1", 30, 2, key=k), 201)
    b.scan("d3", {"libz": "2.0.0"}, 4)                               # no longer exposed
    again = b.w.accept("d3", "A1", 30, 2, key=k)                     # before stale and state
    assert again.status_code == 201 and again.json() == first
    err(b.w.accept("d3", "A1", 31, 2, key=k), 409, "idempotency_key_reuse")
    err(b.w.accept("d1", "A1", 30, 2, key=k), 409, "idempotency_key_reuse")
    k2 = h.new_key()
    r1 = b.w.accept("d3", "A1", 30, 4, key=k2)
    err(r1, 409, "not_exposed")
    b.scan("d3", {"libz": "1.0.0"}, 5)
    r2 = b.w.accept("d3", "A1", 30, 4, key=k2)
    assert (r2.status_code, r2.json()) == (r1.status_code, r1.json()), "refusal replays"
    k3 = h.new_key()                                     # keys are per caller (L171)
    ok(b.w.accept("d1", "A1", 9, 5, key=k3, caller=b.w.t1), 201)
    ok(b.w.accept("d2", "A1", 9, 5, key=k3, caller=b.w.t2), 201)


# --- what an acceptance does (L565-L567, L570, D48) ----------------------------------------

def test_accepted_until_overdue_and_weight(b):                           # L565-L567
    b.amend("A1", 1, severity=95)                                    # fix_by 0 + 7
    bump(b, 9)
    s = b.w.summary()
    assert s == {"day": 9, "open_exposures": 3, "overdue": 3, "exploited_open": 0,
                 "risk": (3 + 1 + 5) * 95 * 5}
    b.accept("d2", "A1", 12, 9)
    b.flag("A1", 9)
    rows = {r["deployment_id"]: r for r in b.w.exposures()}
    assert rows["d2"]["accepted_until"] == 12 and rows["d2"]["overdue"] is False
    assert rows["d2"]["exploited"] is True
    assert rows["d1"]["accepted_until"] is None and rows["d1"]["overdue"] is True
    s = b.w.summary()
    assert s == {"day": 9, "open_exposures": 3, "overdue": 2, "exploited_open": 3,
                 "risk": (3 + 1) * 95 * 5 * 10}
    bump(b, 12)
    assert {r["deployment_id"]: r["accepted_until"] for r in b.w.exposures()}["d2"] == 12
    bump(b, 13)
    rows = {r["deployment_id"]: r for r in b.w.exposures()}
    assert rows["d2"]["accepted_until"] is None and rows["d2"]["overdue"] is True
    assert b.w.summary()["risk"] == (3 + 1 + 5) * 95 * 5 * 10
    # the past keeps each day's answer
    assert b.w.exposures(as_of=8)[1]["accepted_until"] is None
    assert b.w.summary(as_of=10)["overdue"] == 2
    b.compare_all()


def test_highest_covering_until(b):                                      # L566, L570, D48
    b.accept("d3", "A1", 10, 1)
    b.accept("d3", "A1", 6, 2)
    b.accept("d3", "A1", 4, 3)
    assert row(b.w.exposures(b.client("t1")), "d3")["accepted_until"] == 10
    bump(b, 11)
    assert row(b.w.exposures(as_of=3), "d3")["accepted_until"] == 10
    assert row(b.w.exposures(as_of=11), "d3")["accepted_until"] is None
    b.compare_all()


def test_shorter_acceptance_alone(b):                                    # L565, L566
    b.accept("d3", "A1", 4, 3)
    bump(b, 4)
    assert b.w.exposures()[2]["accepted_until"] == 4
    bump(b, 5)
    assert b.w.exposures()[2]["accepted_until"] is None
    assert b.w.exposures(as_of=2)[2]["accepted_until"] is None
    b.compare_all()


def test_acceptance_covers_a_later_exposure_of_the_pair(b):              # D48, L565
    b.accept("d3", "A1", 20, 1)
    b.scan("d3", {"libz": "2.0.0"}, 2)
    b.scan("d3", {"libz": "1.2.0"}, 5)
    row = [r for r in b.w.exposures() if r["deployment_id"] == "d3"][0]
    assert (row["opened_day"], row["accepted_until"]) == (5, 20)
    b.compare_all()


def test_acceptance_after_a_late_scan_opened_earlier(b):                 # L565, L545
    b.accept("d3", "A1", 20, 3)
    b.scan("d10", {"libz": "1.0.0"}, 4)
    b.accept("d10", "A1", 8, 4)
    bump(b, 6)
    b.scan("d10", {"libz": "1.0.0"}, 1)                               # opens day 1 now
    assert b.w.exposures(as_of=2)[1]["accepted_until"] is None
    assert b.w.exposures(as_of=4)[1]["accepted_until"] == 8
    b.compare_all()


def test_overdue_and_weight_after_amended_severity_and_acceptance(b):    # L536, L567
    b.accept("d1", "A1", 50, 1)
    b.amend("A1", 2, severity=95)
    bump(b, 9)
    row = b.w.exposures()[0]
    assert (row["fix_by"], row["overdue"], row["accepted_until"]) == (7, False, 50)
    assert b.w.summary()["risk"] == (1 + 5) * 95 * 5
    b.compare_all()


# --- plans (L568, D49) ---------------------------------------------------------------------

def test_rule_4_skips_accepted(b):                                       # L568, D49
    b.accept("d3", "A1", 30, 1)
    p = b.plan(1, 3)                                     # checked: rule 4 without d3/A1
    for u in p["upgrades"]:
        assert u["deployment_id"] == "d3"
    b.compare_all()


def test_rule_4_still_counts_unaccepted(b):                              # L568, L423
    b.adv("A2", ranges=[{"introduced": "1.0.0", "fixed": "3.0.0"}], severity=40, day=1)
    b.accept("d3", "A1", 30, 1)
    p = b.plan(1, 1)
    assert len(p["upgrades"]) == 1, "rule 4: d3/A2 is open, not accepted and closable"


def test_accepted_on_plan_day_only(b):                                   # L568
    b.accept("d3", "A1", 3, 1)
    b.plan(3, 2)                                         # accepted on day 3: may stay
    p = b.plan(4, 2)                                     # day 4 not covered: rule 4 applies
    assert p["upgrades"], "d3 is in its window on day 4 and A1 is no longer accepted"


# --- upgrades that fail (L575) -------------------------------------------------------------

def test_failed_upgrade_changes_nothing_and_is_planned_again(b):         # L575, L001, L155
    p1 = b.plan(1, 1)
    assert p1["upgrades"], "rule 4: d3/A1 can be closed on day 1"
    before = b.w.deployment("d3")
    bump(b, 2)                                           # the team did not do it: no scan
    assert b.w.deployment("d3") == before
    assert len(b.w.exposures()) == 3
    p2 = b.plan(2, 1)
    assert [u["deployment_id"] for u in p2["upgrades"]] == ["d3"]
    b.scan("d3", {"libz": "2.0.0"}, 3)                   # done a day late
    assert [r["deployment_id"] for r in b.w.exposures()] == ["d1", "d2"]
    b.compare_all()


# --- starting policy (L580) ----------------------------------------------------------------

starting = pytest.mark.skipif(not STARTING, reason="needs ACCEPT_STARTING=1")


@starting
def test_starting_policy_leaves_accepted_off(b):                         # L580
    b.accept("d3", "A1", 9, 1)
    assert b.plan(1, 5)["upgrades"] == []


@starting
def test_starting_policy_plans_the_rest(b):                              # L580, L470-L475
    b.adv("A2", ranges=[{"introduced": "1.0.0", "fixed": "3.0.0"}], severity=40, day=1)
    b.accept("d3", "A1", 9, 1)
    assert b.plan(1, 5)["upgrades"] == [
        {"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "3.0.0"}]

"""Stage 4 late scans and exposures by moment (L530-L545): the 14-day window, the other
requests' stale_time, what a deployment runs now and on past days, and exposures that a late
scan opens earlier, closes earlier or splits."""
from __future__ import annotations

import itertools

import pytest

import helpers as h
from helpers import err, ok
from s4 import S4

R12 = [{"introduced": "1.0.0", "fixed": "2.0.0"}]


@pytest.fixture
def b(w):
    s = S4(w)
    for v in ("1.0.0", "1.2.0", "1.5.0", "2.0.0", "3.0.0"):
        s.rel("libz", v)
    s.rel("api", "1.0.0", requires=[h.req("libz", "1.0.0", None)])
    s.rel("api", "2.0.0")
    return s


_TICKS = itertools.count(1)


def bump(b, day):
    """An accepted request that only moves the clock to `day`."""
    b.rel("tick", f"{next(_TICKS)}.0.0", day=day)


# --- the window (L540, L541, L544) ----------------------------------------------------------

def test_scan_window_fourteen_days(b):                                   # L540
    bump(b, 20)
    b.scan("d1", {"libz": "1.0.0"}, 6)
    err(b.w.scan("d1", 5, {"libz": "1.0.0"}), 409, "stale_time")
    err(b.w.scan("d1", 0, {"libz": "1.0.0"}), 409, "stale_time")
    b.scan("d1", {"libz": "1.2.0"}, 19)
    b.scan("d1", {"libz": "1.2.0"}, 20)
    b.compare_all()


def test_scan_window_at_start(b):                                        # L540
    bump(b, 14)
    b.scan("d1", {"libz": "1.0.0"}, 0)
    bump(b, 15)
    err(b.w.scan("d1", 0, {"libz": "1.0.0"}), 409, "stale_time")
    b.scan("d1", {"libz": "1.0.0"}, 1)


def test_late_scan_does_not_move_the_clock(b):                           # L544, L033
    bump(b, 10)
    b.scan("d3", {"libz": "1.0.0"}, 3)
    assert b.w.summary()["day"] == 10
    bump(b, 10)
    err(b.w.release("x", "1.0.0", 9), 409, "stale_time")


def test_window_counts_from_accepted_days_only(b):                       # L540, L033, D38
    bump(b, 10)
    err(b.w.release("libz", "1.0.0", 30), 409, "already_released")   # refused, day 30
    b.scan("d3", {"libz": "1.0.0"}, 0)                                 # 10 - 14 < 0


def test_late_scan_release_check(b):                                     # L544, L113
    bump(b, 10)
    err(b.w.scan("d3", 4, {"libz": "9.9.9"}), 409, "unknown_release")
    err(b.w.scan("d3", 4, {"libz": "1.0.0", "libz2": "1.0.0"}), 409, "unknown_release")
    err(b.w.scan("d3", -1, {"libz": "1.0.0"}), 422, "validation_failed")
    assert b.w.deployment("d3")["last_scan_day"] is None


@pytest.mark.parametrize("make", [
    lambda w, d: w.release("q", "1.0.0", d),
    lambda w, d: w.advise("Q1", day=d),
    lambda w, d: w.amend("A0", d, severity=1),
    lambda w, d: w.withdraw("A0", d),
    lambda w, d: w.flag("A0", d),
    lambda w, d: w.flag("A0", d, since=0),
    lambda w, d: w.change("d1", d, criticality=2),
    lambda w, d: w.freeze("d1", 30, 31, d),
    lambda w, d: w.yank("libz", "1.0.0", d),
    lambda w, d: w.ops.post("/tokens", {"team_id": "t1", "token": "fresh", "day": d}),
    lambda w, d: w.plan(d, 1),
    lambda w, d: w.accept("d3", "A0", 40, d),
], ids=["release", "advisory", "amendment", "withdrawal", "flag", "flag-since", "change",
        "freeze", "yank", "token", "plan", "acceptance"])
def test_other_requests_keep_stale_time(b, make):                        # L541, L509, L564
    b.adv("A0", ranges=R12, day=0)
    b.scan("d3", {"libz": "1.0.0"}, 0)
    bump(b, 10)
    err(make(b.w, 9), 409, "stale_time")
    err(make(b.w, 0), 409, "stale_time")


# --- what a deployment runs (L531, L542, L543) ---------------------------------------------

def test_late_scan_keeps_present_packages(b):                            # L542, L543
    b.scan("d1", {"libz": "1.5.0"}, 10)
    dep = b.scan("d1", {"libz": "1.0.0", "api": "1.0.0"}, 4)
    now = b.w.deployment("d1")
    assert now["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.5.0"}]
    assert now["last_scan_day"] == 10
    past = b.w.deployment("d1", as_of=4)
    assert past["last_scan_day"] == 4
    assert [p["package"] for p in past["packages"]] == ["api", "libz"]
    assert b.w.deployment("d1", as_of=9) == past
    assert b.w.deployment("d1", as_of=3)["last_scan_day"] is None
    assert b.w.deployment("d1", as_of=10) == now
    b.compare_all()


def test_late_scan_reply_is_the_deployment_record(b):                    # L110, L542
    b.scan("d1", {"libz": "1.5.0"}, 10)
    dep = ok(b.w.scan("d1", 4, {"libz": "1.0.0"}))["deployment"]
    assert dep == b.w.deployment("d1"), "the reply shows the deployment as it is now"


def test_first_scan_arrives_late(b):                                     # L543, L531
    bump(b, 10)
    b.scan("d2", {"libz": "1.2.0"}, 5)
    d = b.w.deployment("d2")
    assert d["last_scan_day"] == 5 and d["packages"][0]["version"] == "1.2.0"
    b.compare_all()


def test_same_day_late_scan_wins_by_acceptance_order(b):                 # L530, L531
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 5)
    bump(b, 8)
    b.scan("d3", {"libz": "2.0.0"}, 5)                       # accepted later, same day 5
    assert b.w.exposures() == [] and b.w.exposures(as_of=5) == []
    assert b.w.deployment("d3", as_of=5)["packages"][0]["version"] == "2.0.0"
    b.compare_all()


def test_late_scan_between_two_scans(b):                                 # L542
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d3", {"libz": "1.5.0"}, 10)
    b.scan("d3", {"libz": "1.2.0"}, 6)
    assert b.w.deployment("d3")["packages"][0]["version"] == "1.5.0"
    assert b.w.deployment("d3", as_of=6)["packages"][0]["version"] == "1.2.0"
    assert b.w.deployment("d3", as_of=5)["packages"][0]["version"] == "1.0.0"
    b.compare_all()


# --- exposures rewritten (L534, L535, L539, L545) ------------------------------------------

def test_late_scan_opens_earlier(b):                                     # L545, L535
    b.adv("A1", ranges=R12, severity=75, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 10)
    assert b.w.exposures()[0]["opened_day"] == 10
    b.scan("d3", {"libz": "1.2.0"}, 4)
    row = b.w.exposures()[0]
    assert (row["opened_day"], row["fix_by"], row["version"]) == (4, 34, "1.0.0")
    assert b.w.exposures(as_of=4)[0]["version"] == "1.2.0"
    assert b.w.exposures(as_of=3) == []
    b.compare_all()


def test_late_scan_splits_an_exposure(b):                                # L545, L132, L534
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d3", {"libz": "1.0.0"}, 10)
    assert b.w.exposures()[0]["opened_day"] == 2
    b.scan("d3", {"libz": "2.0.0"}, 5)
    assert b.w.exposures()[0]["opened_day"] == 10, "re-opened by the day-10 scan"
    assert b.w.exposures(as_of=4)[0]["opened_day"] == 2
    assert b.w.exposures(as_of=5) == [] and b.w.exposures(as_of=9) == []
    assert b.w.summary(as_of=7)["open_exposures"] == 0
    b.compare_all()


def test_late_scan_closes_earlier(b):                                    # L545
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d3", {"libz": "2.0.0"}, 12)
    b.scan("d3", {"libz": "3.0.0"}, 6)
    assert b.w.exposures(as_of=5)[0]["opened_day"] == 2
    assert b.w.exposures(as_of=6) == []
    assert b.w.exposures(as_of=11) == []
    b.compare_all()


def test_late_scan_before_publication_opens_at_publication(b):           # L533, L535
    b.adv("A1", ranges=R12, severity=50, day=6)
    b.scan("d3", {"libz": "1.0.0"}, 8)
    b.scan("d3", {"libz": "1.0.0"}, 3)
    row = b.w.exposures()[0]
    assert (row["opened_day"], row["fix_by"]) == (6, 96)
    assert b.w.exposures(as_of=5) == []
    b.compare_all()


def test_late_scan_after_withdrawal_opens_nothing(b):                    # L533, L505
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.withdraw("A1", 3)
    bump(b, 8)
    b.scan("d3", {"libz": "1.0.0"}, 5)
    assert b.w.exposures() == [] and b.w.exposures(as_of=5) == []
    b.scan("d1", {"libz": "1.0.0"}, 2)
    assert [r["deployment_id"] for r in b.w.exposures(as_of=2)] == ["d1"]
    assert b.w.exposures(as_of=3) == []
    b.compare_all()


def test_late_scan_into_an_amended_past(b):                              # L532, L545
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.amend("A1", 6, ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}])
    b.scan("d3", {"libz": "1.5.0"}, 8)
    assert b.w.exposures() == []
    b.scan("d3", {"libz": "1.5.0"}, 3)
    assert b.w.exposures(as_of=3)[0]["opened_day"] == 3
    assert b.w.exposures(as_of=5)[0]["opened_day"] == 3
    assert b.w.exposures(as_of=6) == []
    b.compare_all()


def test_late_scan_changes_version_and_via_of_past_days(b):              # L539
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d3", {"libz": "1.0.0"}, 9)
    b.scan("d3", {"libz": "1.5.0", "api": "1.0.0"}, 5)
    past = b.w.exposures(as_of=5)[0]
    assert (past["version"], past["via"], past["opened_day"]) == ("1.5.0", ["api"], 2)
    now = b.w.exposures()[0]
    assert (now["version"], now["via"], now["opened_day"]) == ("1.0.0", ["libz"], 2)
    b.compare_all()


def test_late_scan_keeps_the_present_and_plans(b):                       # L537, L542, L001
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.scan("d3", {"libz": "2.0.0"}, 9)
    b.scan("d3", {"libz": "1.0.0"}, 4)
    assert b.w.exposures() == [], "the day-9 scan still decides what runs now"
    assert b.plan(9, 3)["upgrades"] == []
    assert len(b.w.exposures(as_of=8)) == 1
    b.compare_all()


def test_late_scan_risk_and_overdue_in_the_past(b):                      # L536, L545, L160
    b.adv("A1", ranges=R12, severity=95, day=0)                          # +7
    b.scan("d1", {"libz": "1.0.0"}, 12)                                   # crit 3
    b.scan("d1", {"libz": "1.0.0"}, 1)
    row = b.w.exposures()[0]
    assert (row["opened_day"], row["fix_by"], row["overdue"]) == (1, 8, True)
    s = b.w.summary(as_of=9)
    assert s == {"day": 9, "open_exposures": 1, "overdue": 1, "exploited_open": 0,
                 "risk": 3 * 95 * 5}
    b.compare_all()


@pytest.mark.restart
def test_late_scan_history_survives_restart(b, needs_restart):           # L538, L029
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d3", {"libz": "1.0.0"}, 10)
    b.scan("d3", {"libz": "2.0.0"}, 5)
    b.flag("A1", 11, since=3)
    h.restart_service()
    b.compare_all()

"""Stage 4 reading what was known (L550-L556, D45, D46): `known` with `as_of` on GET
/exposures and GET /summary, its syntax and scope, the cut in acceptance order, and answers
that stay fixed after later requests and restarts."""
from __future__ import annotations

import itertools

import pytest

import helpers as h
from helpers import err, ok
from s4 import S4

R12 = [{"introduced": "1.0.0", "fixed": "2.0.0"}]
_TICKS = itertools.count(1)


@pytest.fixture
def b(w):
    s = S4(w)
    for v in ("1.0.0", "1.2.0", "2.0.0"):
        s.rel("libz", v)
    return s


def bump(b, day):
    b.rel("tick", f"{next(_TICKS)}.0.0", day=day)


def q(w, path, params):
    return w.ops.http.get(path, params=params, headers={"Authorization": f"Bearer {h.OPS}"})


# --- syntax and scope (L550, L551, L555, D45) ---------------------------------------------

@pytest.mark.parametrize("path", ["/exposures", "/summary"])
def test_known_syntax(b, path):                                          # L551, D45
    bump(b, 10)
    w = b.w
    good = [{"as_of": 3, "known": 3}, {"as_of": 3, "known": 10}, {"as_of": 10, "known": 10},
            {"as_of": "3", "known": "007"}, {"as_of": 0, "known": 0}]
    for params in good:
        assert q(w, path, params).status_code == 200, params
    bad = [{"known": 5}, {"known": 10}, {"as_of": 5, "known": 4}, {"as_of": 5, "known": 11},
           {"as_of": 5, "known": ""}, {"as_of": 5, "known": "x"}, {"as_of": 5, "known": "-6"},
           {"as_of": 5, "known": "+6"}, {"as_of": 5, "known": "6.0"}, {"as_of": 5, "known": " 6"},
           {"as_of": 5, "known": "٦"}, {"as_of": 11, "known": 11}, {"as_of": "", "known": 6},
           {"as_of": 5, "known": 99999999999999999999}]
    for params in bad:
        err(q(w, path, params), 422, "validation_failed")
    err(q(w, path, [("as_of", "5"), ("known", "6"), ("known", "6")]), 422, "validation_failed")
    err(q(w, path, [("as_of", "5"), ("as_of", "5"), ("known", "6")]), 422, "validation_failed")


def test_known_with_paging_and_filters(b):                               # L550, L139
    b.adv("A1", ranges=R12, severity=50, day=1)
    for d in ("d1", "d2", "d3", "d10"):
        b.scan(d, {"libz": "1.0.0"}, 1)
    bump(b, 4)
    page = ok(q(b.w, "/exposures", {"as_of": 2, "known": 3, "limit": 2}))
    assert page["has_more"] is True and len(page["exposures"]) == 2
    nxt = ok(q(b.w, "/exposures", {"as_of": 2, "known": 3, "limit": 2,
                                   "after": "d10/A1"}))
    assert [e["deployment_id"] for e in page["exposures"] + nxt["exposures"]] == \
        ["d1", "d10", "d2", "d3"]
    assert ok(q(b.w, "/exposures", {"as_of": 2, "known": 3, "ecosystem": "heron"})) == \
        {"exposures": [], "has_more": False}
    t1 = b.w.exposures(b.client("t1"), as_of=2, known=3)
    assert [e["deployment_id"] for e in t1] == ["d1", "d3"]


def test_known_not_on_deployments(b):                                    # L555, D45
    bump(b, 5)
    err(q(b.w, "/deployments/d1", {"as_of": 3, "known": 4}), 422, "validation_failed")
    err(q(b.w, "/deployments/d1", {"known": 4}), 422, "validation_failed")
    err(b.w.t1.get("/deployments/d1", params={"as_of": 3, "known": 4}), 422,
        "validation_failed")


def test_known_callers(b):                                               # L075, L076
    bump(b, 5)
    err(b.w.anon.get("/summary", params={"as_of": 3, "known": 4}), 401, "unauthenticated")
    err(b.w.t1.get("/summary", params={"as_of": 3, "known": 4}), 403, "forbidden")
    err(b.w.feed.get("/exposures", params={"as_of": 3, "known": 4}), 403, "forbidden")
    ok(b.w.t1.get("/exposures", params={"as_of": 3, "known": 4}))


# --- the cut (L552-L554, D46) --------------------------------------------------------------

def test_known_hides_a_late_scan_accepted_after_the_cut(b):              # L552, L553
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 8)
    bump(b, 10)
    bump(b, 12)
    b.scan("d3", {"libz": "1.2.0"}, 3)                    # accepted after the first day-12
    assert b.w.exposures(as_of=5)[0]["opened_day"] == 3
    assert b.w.exposures(as_of=5, known=10) == []
    assert b.w.exposures(as_of=10, known=10)[0]["opened_day"] == 8
    assert b.w.exposures(as_of=10, known=11)[0]["opened_day"] == 8
    assert b.w.exposures(as_of=10, known=12)[0]["opened_day"] == 3
    s = b.w.summary(as_of=5, known=10)
    assert s == {"day": 5, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    assert b.w.summary(as_of=5, known=12)["open_exposures"] == 1
    b.compare_all()


def test_late_scan_before_any_later_day_is_known_that_day(b):            # L552, D46
    b.adv("A1", ranges=R12, severity=50, day=1)
    bump(b, 10)
    b.scan("d3", {"libz": "1.0.0"}, 4)                    # still day 10: known on day 10
    bump(b, 11)
    assert b.w.exposures(as_of=6, known=10)[0]["opened_day"] == 4
    assert b.w.exposures(as_of=6, known=9) == []
    b.compare_all()


def test_refusals_and_replays_do_not_cut(b):                              # D46
    b.adv("A1", ranges=R12, severity=50, day=1)
    k = h.new_key()
    ok(b.w.release("libz", "5.0.0", 10, key=k), 201)
    b.m.release("libz", "5.0.0", 10)
    err(b.w.release("libz", "1.0.0", 13), 409, "already_released")   # refused, day 13
    again = b.w.release("libz", "5.0.0", 10, key=k)                  # replay
    assert again.status_code == 201
    b.scan("d3", {"libz": "1.0.0"}, 4)
    bump(b, 11)
    assert b.w.exposures(as_of=4, known=10)[0]["opened_day"] == 4
    b.compare_all()


def test_two_corrections_of_one_day_at_different_cuts(b):                # L552, D46
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "2.0.0"}, 2)
    bump(b, 10)
    b.scan("d3", {"libz": "1.0.0"}, 4)                    # known from day 10
    bump(b, 12)
    b.scan("d3", {"libz": "1.2.0"}, 4)                    # same day, later: known from 12
    b.scan("d3", {"libz": "2.0.0"}, 6)                    # closes from 6, known from 12
    bump(b, 14)
    b.scan("d3", {"libz": "2.0.0"}, 3)                    # opens nothing; known from 14
    assert b.w.exposures(as_of=5, known=9) == []
    assert [(r["version"], r["opened_day"]) for r in b.w.exposures(as_of=5, known=10)] == \
        [("1.0.0", 4)]
    assert [(r["version"], r["opened_day"]) for r in b.w.exposures(as_of=5, known=12)] == \
        [("1.2.0", 4)]
    assert len(b.w.exposures(as_of=7, known=11)) == 1
    assert b.w.exposures(as_of=7, known=12) == []
    assert b.w.exposures(as_of=3, known=13) == []
    b.compare_all()


def test_known_hides_a_late_flag(b):                                     # L552, L525
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d1", {"libz": "1.0.0"}, 1)                     # crit 3
    bump(b, 10)
    b.flag("A1", 12, since=4)
    assert b.w.summary(as_of=6, known=10)["exploited_open"] == 0
    assert b.w.summary(as_of=6, known=10)["risk"] == 150
    assert b.w.summary(as_of=6, known=12)["risk"] == 1500
    assert b.w.exposures(as_of=6, known=11)[0]["exploited"] is False
    assert b.w.exposures(as_of=6)[0]["exploited"] is True
    b.compare_all()


def test_known_and_acceptances(b):                                       # L553, L566
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d1", {"libz": "1.0.0"}, 1)
    bump(b, 5)
    b.accept("d1", "A1", 20, 6)
    assert b.w.exposures(as_of=6, known=6)[0]["accepted_until"] == 20
    assert b.w.exposures(as_of=5, known=6)[0]["accepted_until"] is None
    assert b.w.summary(as_of=6, known=6)["risk"] == 0
    assert b.w.summary(as_of=5, known=5)["risk"] == 150
    b.compare_all()


def test_known_equal_highest_same_as_as_of(b):                            # L554
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 6)
    b.scan("d1", {"libz": "1.0.0"}, 9)
    b.scan("d3", {"libz": "1.2.0"}, 2)
    b.flag("A1", 9, since=3)
    for d in range(10):
        assert b.w.exposures(as_of=d, known=9) == b.w.exposures(as_of=d)
        assert b.w.summary(as_of=d, known=9) == b.w.summary(as_of=d)


def test_known_answers_fixed_after_later_requests(b):                    # L556
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 3)
    b.scan("d1", {"libz": "1.0.0"}, 5)
    bump(b, 7)
    kept = {(k, d): (b.w.exposures(as_of=d, known=k), b.w.summary(as_of=d, known=k))
            for k in range(7) for d in range(k + 1)}     # day 7 is not over yet
    b.scan("d3", {"libz": "2.0.0"}, 2)
    b.scan("d10", {"libz": "1.2.0"}, 4)
    b.flag("A1", 8, since=1)
    b.amend("A1", 9, severity=95)
    b.accept("d1", "A1", 30, 9)
    b.scan("d1", {"libz": "2.0.0"}, 9)
    for (k, d), (ex, su) in kept.items():
        assert b.w.exposures(as_of=d, known=k) == ex, f"L556 known {k} as_of {d}"
        assert b.w.summary(as_of=d, known=k) == su, f"L556 known {k} as_of {d}"
    b.compare_all()


@pytest.mark.restart
def test_known_survives_restart(b, needs_restart):                       # L556, L029
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 3)
    bump(b, 7)
    bump(b, 8)
    b.scan("d3", {"libz": "2.0.0"}, 2)
    b.flag("A1", 9, since=2)
    h.restart_service()
    b.compare_all()

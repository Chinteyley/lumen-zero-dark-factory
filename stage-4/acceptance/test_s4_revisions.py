"""Stage 4 amendments, withdrawals and late exploit flags (L500-L513, L520-L525, D42-D44,
D47): request contract, check order, idempotency, records, and their effect on exposures,
fix-by days and risk now and in the past."""
from __future__ import annotations

import httpx
import pytest

import helpers as h
from helpers import err, ok
from s4 import S4

R12 = [{"introduced": "1.0.0", "fixed": "2.0.0"}]


def record(adv_id="A1", ranges=None, severity=50, likelihood=100, published=0,
           exploited=None, amended=None, withdrawn=None, eco="plain", package="libz"):
    return {"advisory_id": adv_id, "ecosystem": eco, "package": package,
            "ranges": ranges if ranges is not None else R12, "severity": severity,
            "likelihood": likelihood, "published_day": published, "exploited_day": exploited,
            "amended_day": amended, "withdrawn_day": withdrawn}


@pytest.fixture
def b(w):
    s = S4(w)
    for v in ("1.0.0", "1.2.0", "1.5.0", "2.0.0", "3.0.0"):
        s.rel("libz", v)
    return s


# --- amendment and withdrawal records (L500, L503, L504, L510-L513, D43, D47) -------------

def test_amendment_both_fields_record(w):                               # L500, L503, L510, L511
    ok(w.advise("A1", ranges=R12, severity=50, day=1), 201)
    new = [{"introduced": "1.0.0", "fixed": "1.3.0"}]
    r = ok(w.amend("A1", 3, ranges=new, severity=85))
    want = record(ranges=new, severity=85, published=1, amended=3)
    assert r == {"advisory": want}
    assert ok(w.ops.get("/advisories/A1")) == {"advisory": want}


def test_created_record_carries_null_revision_days(w):                  # L511, L512
    r = ok(w.advise("A1", ranges=R12, day=2), 201)
    assert r == {"advisory": record(published=2)}


def test_amend_severity_keeps_ranges_and_ranges_keep_severity(w):       # L503, D47
    ok(w.advise("A1", ranges=R12, severity=50, day=1), 201)
    r = ok(w.amend("A1", 2, severity=95))["advisory"]
    assert r == record(severity=95, published=1, amended=2)
    new = [{"introduced": None, "fixed": "1.5.0"}, {"introduced": "3.0.0", "fixed": None}]
    r = ok(w.amend("A1", 4, ranges=new))["advisory"]
    assert r == record(ranges=new, severity=95, published=1, amended=4)
    assert ok(w.ops.get("/advisories/A1"))["advisory"] == r


def test_amendment_repeating_values_still_sets_amended_day(w):          # D47, L511
    ok(w.advise("A1", ranges=R12, severity=50, day=1), 201)
    r = ok(w.amend("A1", 6, ranges=R12, severity=50))["advisory"]
    assert r["amended_day"] == 6 and r["ranges"] == R12 and r["severity"] == 50


def test_amended_day_is_the_last_amendment(w):                          # L511
    ok(w.advise("A1", day=0), 201)
    ok(w.amend("A1", 2, severity=60))
    ok(w.amend("A1", 2, severity=61))
    ok(w.amend("A1", 5, severity=62))
    a = ok(w.ops.get("/advisories/A1"))["advisory"]
    assert (a["amended_day"], a["severity"]) == (5, 62)


def test_amendment_keeps_ranges_as_written(w):                          # L215, L510
    ok(w.release("libz", "1.0", eco="heron"), 201)
    ok(w.advise("H1", ranges=[{"introduced": None, "fixed": "2.0"}], eco="heron"), 201)
    new = [{"introduced": "0!1.0", "fixed": "2.0.post1"}]
    r = ok(w.amend("H1", 1, ranges=new))["advisory"]
    assert r["ranges"] == new and r["ecosystem"] == "heron"


def test_withdrawal_record_and_get(w):                                  # L504, L512, L513, D43
    ok(w.advise("A1", ranges=R12, severity=50, day=1), 201)
    ok(w.amend("A1", 2, severity=75))
    r = ok(w.withdraw("A1", 4))
    want = record(severity=75, published=1, amended=2, withdrawn=4)
    assert r == {"advisory": want}
    assert ok(w.ops.get("/advisories/A1")) == {"advisory": want}


def test_flag_reply_carries_revision_days(w):                           # L510-L512
    ok(w.advise("A1", day=1), 201)
    ok(w.amend("A1", 2, severity=99))
    r = ok(w.flag("A1", 3))["advisory"]
    assert r == record(severity=99, published=1, exploited=3, amended=2)


# --- withdrawn advisories refuse revisions (L507, D44) -----------------------------------

def test_withdrawn_refuses_amend_withdraw_flag(w):                      # L507
    ok(w.advise("A1", day=1), 201)
    ok(w.withdraw("A1", 2))
    err(w.amend("A1", 3, severity=10), 409, "withdrawn")
    err(w.withdraw("A1", 3), 409, "withdrawn")
    err(w.flag("A1", 3), 409, "withdrawn")
    err(w.flag("A1", 3, since=1), 409, "withdrawn")
    a = ok(w.ops.get("/advisories/A1"))["advisory"]
    assert a == record(published=1, withdrawn=2)
    # the refusals did not raise the highest day (L033)
    ok(w.release("libz", "1.0.0", 2), 201)


def test_flagged_then_withdrawn_refuses_flag_as_withdrawn(w):           # D44, L507
    ok(w.advise("A1", day=1), 201)
    ok(w.flag("A1", 2))
    ok(w.withdraw("A1", 3))
    err(w.flag("A1", 3), 409, "withdrawn")                   # not already_exploited
    err(w.flag("A1", 3, since=0), 409, "withdrawn")           # not before_publication


def test_stale_before_withdrawn(w):                                      # D42, L055
    ok(w.advise("A1", day=1), 201)
    ok(w.withdraw("A1", 5))
    err(w.amend("A1", 4, severity=10), 409, "stale_time")
    err(w.withdraw("A1", 4), 409, "stale_time")
    err(w.flag("A1", 4), 409, "stale_time")


def test_withdrawn_advisory_cannot_be_republished(w):                    # L104
    ok(w.advise("A1", day=1), 201)
    ok(w.withdraw("A1", 2))
    err(w.advise("A1", day=3), 409, "already_exists")


# --- amendment and withdrawal bodies (L501, L502, L504, D42) -----------------------------

BAD_AMEND = [
    {"day": 3},                                                          # neither field
    {"day": 3, "likelihood": 10},                                        # D47
    {"day": 3, "severity": 50, "likelihood": 10},
    {"day": 3, "severity": 50, "advisory_id": "A1"},
    {"day": 3, "severity": 50, "package": "libz"},
    {"day": 3, "severity": 50, "extra": None},
    {"severity": 50},                                                    # no day
    {"day": -1, "severity": 50},
    {"day": 3.0, "severity": 50},
    {"day": True, "severity": 50},
    {"day": "3", "severity": 50},
    {"day": None, "severity": 50},
    {"day": 3, "severity": 101},
    {"day": 3, "severity": -1},
    {"day": 3, "severity": 50.0},
    {"day": 3, "severity": True},
    {"day": 3, "severity": "50"},
    {"day": 3, "severity": None},
    {"day": 3, "ranges": None},
    {"day": 3, "ranges": []},
    {"day": 3, "ranges": [{"introduced": None, "fixed": None}] * 11},
    {"day": 3, "ranges": {"introduced": None, "fixed": "1.0.0"}},
    {"day": 3, "ranges": [{"introduced": "1.0.0"}]},
    {"day": 3, "ranges": [{"introduced": "1.0.0", "fixed": None, "x": 1}]},
    {"day": 3, "ranges": [{"introduced": "2.0.0", "fixed": "1.0.0"}]},
    {"day": 3, "ranges": [{"introduced": "1.0.0", "fixed": "1.0.0"}]},
    {"day": 3, "ranges": [{"introduced": "1.0", "fixed": None}]},        # not plain
    {"day": 3, "ranges": [{"introduced": None, "fixed": "v2.0.0"}]},
    {"day": 3, "ranges": [{"introduced": None, "fixed": 2}]},
    {"day": 3, "ranges": ["1.0.0"]},
    {"day": 3, "ranges": R12, "severity": 200},
]


@pytest.mark.parametrize("body", BAD_AMEND)
def test_amendment_body_422(w, body):                                    # L501, L502, L052
    ok(w.advise("A1", ranges=R12, day=0), 201)
    err(w.feed.post("/advisories/A1/amendments", body), 422, "validation_failed")
    assert ok(w.ops.get("/advisories/A1"))["advisory"] == record()


def test_amendment_ten_ranges_ok(w):                                     # L502, L101
    ok(w.advise("A1", day=0), 201)
    ranges = [{"introduced": f"{i}.0.0", "fixed": f"{i}.1.0"} for i in range(1, 11)]
    assert ok(w.amend("A1", 0, ranges=ranges))["advisory"]["ranges"] == ranges


@pytest.mark.parametrize("content", [b"", b"not json", b"[]", b"null", b'{"day": 3,',
                                     b'"day"'])
def test_amendment_malformed_422(w, content):                            # L052
    ok(w.advise("A1", day=0), 201)
    err(w.feed.post("/advisories/A1/amendments", content=content), 422, "validation_failed")


def test_amendment_ranges_in_the_advisory_ecosystem(w):                  # L502, L212
    ok(w.advise("W1", ranges=[{"introduced": None, "fixed": "2.0.0"}], eco="wren"), 201)
    ok(w.amend("W1", 0, ranges=[{"introduced": "2.0.0-rc.1", "fixed": "2.0.0"}]))
    err(w.amend("W1", 0, ranges=[{"introduced": "2.0.0", "fixed": "2.0.0-rc.1"}]), 422,
        "validation_failed")
    err(w.amend("W1", 0, ranges=[{"introduced": "1.0.0+a", "fixed": "1.0.0+b"}]), 422,
        "validation_failed")                                             # same version
    err(w.amend("W1", 0, ranges=[{"introduced": None, "fixed": "1.0"}]), 422,
        "validation_failed")
    ok(w.advise("H1", ranges=[{"introduced": None, "fixed": "2.0"}], eco="heron"), 201)
    ok(w.amend("H1", 0, ranges=[{"introduced": "1.0", "fixed": "1.0.post1"}]))
    err(w.amend("H1", 0, ranges=[{"introduced": "1.0", "fixed": "1.0.0"}]), 422,
        "validation_failed")                                             # same version
    err(w.amend("H1", 0, ranges=[{"introduced": None, "fixed": "2.0.rc1"}]), 422,
        "validation_failed")
    ok(w.advise("C1", ranges=[{"introduced": None, "fixed": "2.0"}], eco="crane"), 201)
    ok(w.amend("C1", 0, ranges=[{"introduced": "1.0~rc1", "fixed": "1.0"}]))
    err(w.amend("C1", 0, ranges=[{"introduced": "1.0", "fixed": "1.0~rc1"}]), 422,
        "validation_failed")


@pytest.mark.parametrize("body", [
    {}, {"day": 3, "severity": 50}, {"day": 3, "ranges": R12}, {"day": 3, "reason": "x"},
    {"day": -1}, {"day": True}, {"day": 3.5}, {"day": "3"}, {"day": None},
])
def test_withdrawal_body_422(w, body):                                   # L504, L052, L053
    ok(w.advise("A1", ranges=R12, day=0), 201)
    err(w.feed.post("/advisories/A1/withdrawal", body), 422, "validation_failed")
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["withdrawn_day"] is None


# --- callers, path, check order (L508, D42) ----------------------------------------------

@pytest.mark.parametrize("path,body", [
    ("/advisories/A1/amendments", {"day": 1, "severity": 10}),
    ("/advisories/A1/withdrawal", {"day": 1}),
])
def test_revision_callers(w, path, body):                                # L508, L070-L072
    ok(w.advise("A1", day=0), 201)
    err(w.anon.post(path, body), 401, "unauthenticated")
    err(w.feed.post(path, body, token="who"), 401, "unauthenticated")
    for caller in (w.scanner, w.ops, w.t1, w.t2):
        err(caller.post(path, body), 403, "forbidden")
    a = ok(w.ops.get("/advisories/A1"))["advisory"]
    assert a["amended_day"] is None and a["withdrawn_day"] is None


@pytest.mark.parametrize("kind", ["amendments", "withdrawal"])
def test_revision_check_order(w, kind):                                  # L055, D42
    body = {"day": 1, "severity": 10} if kind == "amendments" else {"day": 1}
    bad = {"day": 1, "severity": 10, "zz": 1}
    ok(w.advise("A1", day=0), 201)
    # token before role before path
    err(w.anon.post(f"/advisories/nope/{kind}", bad), 401, "unauthenticated")
    err(w.scanner.post(f"/advisories/nope/{kind}", bad), 403, "forbidden")
    # path before body
    err(w.feed.post(f"/advisories/nope/{kind}", bad), 404, "not_found")
    err(w.feed.post(f"/advisories/nope/{kind}", body), 404, "not_found")
    # body before stale_time
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.feed.post(f"/advisories/A1/{kind}", {**bad, "day": 1}), 422, "validation_failed")
    err(w.feed.post(f"/advisories/A1/{kind}", body), 409, "stale_time")


def test_revision_key_required(w):                                       # L506, L170
    ok(w.advise("A1", day=0), 201)
    for path, body in (("/advisories/A1/amendments", {"day": 1, "severity": 10}),
                       ("/advisories/A1/withdrawal", {"day": 1})):
        err(w.feed.post(path, body, key=None), 422, "validation_failed")
        err(w.feed.post(path, body, key=""), 422, "validation_failed")
        err(w.feed.post(path, body, key="k" * 201), 422, "validation_failed")
    a = ok(w.ops.get("/advisories/A1"))["advisory"]
    assert a["amended_day"] is None and a["withdrawn_day"] is None
    ok(w.feed.post("/advisories/A1/amendments", {"day": 1, "severity": 10}, key="k" * 200))


def test_amendment_replay_and_reuse(w):                                  # L506, L172-L175
    ok(w.advise("A1", day=0), 201)
    k = h.new_key()
    first = ok(w.amend("A1", 2, severity=80, key=k))
    ok(w.amend("A1", 3, severity=20))
    again = w.amend("A1", 2, severity=80, key=k)                 # before stale_time
    assert again.status_code == 200 and again.json() == {"advisory": first["advisory"]}
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["severity"] == 20, "replay changed"
    err(w.amend("A1", 3, severity=81, key=k), 409, "idempotency_key_reuse")
    err(w.feed.post("/advisories/A1/withdrawal", {"day": 3}, key=k), 409,
        "idempotency_key_reuse")
    ok(w.advise("A2", day=3), 201)
    err(w.amend("A2", 3, severity=80, key=k), 409, "idempotency_key_reuse")   # other path
    # a body error is answered before the key is looked at (D42 order)
    err(w.amend("A1", 3, key=k), 422, "validation_failed")


def test_withdrawal_replay_and_refusal_replay(w):                        # L506, L173
    ok(w.advise("A1", day=0), 201)
    k = h.new_key()
    first = ok(w.withdraw("A1", 1, key=k))
    again = w.withdraw("A1", 1, key=k)
    assert again.status_code == 200 and again.json() == first
    k2 = h.new_key()
    r1 = w.withdraw("A1", 2, key=k2)
    err(r1, 409, "withdrawn")
    r2 = w.withdraw("A1", 2, key=k2)
    assert (r2.status_code, r2.json()) == (r1.status_code, r1.json())


def test_revisions_raise_highest_day(w):                                 # L509, L033
    ok(w.advise("A1", day=0), 201)
    ok(w.amend("A1", 7, severity=10))
    assert w.summary()["day"] == 7
    err(w.release("libz", "1.0.0", 6), 409, "stale_time")
    ok(w.advise("A2", day=7), 201)
    ok(w.withdraw("A2", 9))
    assert w.summary()["day"] == 9
    err(w.amend("A1", 8, severity=11), 409, "stale_time")


# --- effect on exposures (L503, L505, L531-L536) ------------------------------------------

def test_amend_narrows_closes_and_widens_opens(b):                       # L503, L534, L535
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d1", {"libz": "1.5.0"}, 1)
    b.scan("d3", {"libz": "1.2.0"}, 1)
    b.amend("A1", 3, ranges=[{"introduced": "1.0.0", "fixed": "1.3.0"}])
    rows = b.w.exposures()
    assert [(r["deployment_id"], r["opened_day"]) for r in rows] == [("d3", 1)]
    b.amend("A1", 5, ranges=[{"introduced": "1.0.0", "fixed": "3.0.0"}])
    rows = {r["deployment_id"]: r for r in b.w.exposures()}
    assert rows["d1"]["opened_day"] == 5 and rows["d1"]["fix_by"] == 95, "L132 new exposure"
    assert rows["d3"]["opened_day"] == 1 and rows["d3"]["fix_by"] == 91, "D4 continues"
    b.compare_all()


def test_severity_amendment_moves_fix_by_by_day_read(b):                 # L536, L009 superseded
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    assert b.w.exposures()[0]["fix_by"] == 91
    b.amend("A1", 5, severity=95)                                        # +7
    row = b.w.exposures()[0]
    assert (row["opened_day"], row["fix_by"], row["overdue"]) == (1, 8, False)
    b.rel("zz", "1.0.0", day=10)
    row = b.w.exposures()[0]
    assert (row["fix_by"], row["overdue"]) == (8, True)
    assert b.w.exposures(as_of=4)[0]["fix_by"] == 91, "severity of the day read"
    assert b.w.exposures(as_of=5)[0]["fix_by"] == 8
    assert b.w.exposures(as_of=9)[0]["overdue"] is True
    assert b.w.exposures(as_of=8)[0]["overdue"] is False
    s9 = b.w.summary(as_of=9)
    assert s9["overdue"] == 1 and s9["risk"] == 1 * 95 * 5        # d3 criticality 1
    assert b.w.summary(as_of=4)["risk"] == 1 * 50
    b.amend("A1", 12, severity=10)                                       # +180
    row = b.w.exposures()[0]
    assert (row["fix_by"], row["overdue"]) == (181, False)
    assert b.w.exposures(as_of=11)[0]["fix_by"] == 8
    b.compare_all()


def test_severity_amendment_same_day_uses_end_of_day(b):                 # L536, D35
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.amend("A1", 3, severity=95)
    b.amend("A1", 3, severity=75)
    assert b.w.exposures(as_of=3)[0]["fix_by"] == 31
    assert b.w.exposures(as_of=2)[0]["fix_by"] == 91
    b.compare_all()


def test_same_day_close_and_reopen_is_a_new_exposure(b):                 # L535, L132, D8
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.amend("A1", 4, ranges=[{"introduced": "1.2.0", "fixed": "2.0.0"}])
    b.amend("A1", 4, ranges=R12)
    row = b.w.exposures()[0]
    assert row["opened_day"] == 4 and row["fix_by"] == 94
    assert b.w.exposures(as_of=3)[0]["opened_day"] == 1
    b.compare_all()


def test_same_day_open_and_close_never_shows(b):                         # L535, D8
    b.adv("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.1.0"}], severity=50, day=1)
    b.scan("d3", {"libz": "1.2.0"}, 1)
    b.amend("A1", 2, ranges=R12)
    b.amend("A1", 2, ranges=[{"introduced": "1.0.0", "fixed": "1.1.0"}])
    assert b.w.exposures() == [] and b.w.exposures(as_of=2) == []
    b.compare_all()


def test_withdrawal_closes_and_opens_nothing(b):                         # L505, L533
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.adv("A2", ranges=R12, severity=40, day=1)
    b.scan("d1", {"libz": "1.0.0"}, 1)
    b.scan("d3", {"libz": "1.2.0"}, 2)
    b.withdraw("A1", 4)
    assert {r["advisory_id"] for r in b.w.exposures()} == {"A2"}
    b.scan("d2", {"libz": "1.5.0"}, 5)                                   # no A1 exposure
    b.amend("A2", 6, severity=41)
    assert {(r["deployment_id"], r["advisory_id"]) for r in b.w.exposures()} == \
        {("d1", "A2"), ("d2", "A2"), ("d3", "A2")}
    assert {r["advisory_id"] for r in b.w.exposures(as_of=3)} == {"A1", "A2"}
    assert b.w.summary(as_of=3)["open_exposures"] == 4
    assert b.w.summary()["open_exposures"] == 3
    b.compare_all()


def test_withdrawal_same_day_as_publication(b):                          # L533, D8
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.adv("A1", ranges=R12, day=2)
    b.withdraw("A1", 2)
    assert b.w.exposures() == [] and b.w.exposures(as_of=2) == []
    assert b.w.exposures(as_of=1) == []
    b.compare_all()


def test_withdrawn_advisory_not_planned(b):                              # L505, D49
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.withdraw("A1", 2)
    assert b.plan(2, 3)["upgrades"] == []


def test_amended_ranges_drive_plans(b):                                  # L503, L154, D49
    b.adv("A1", ranges=R12, severity=95, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.amend("A1", 2, ranges=[{"introduced": "1.0.0", "fixed": "3.0.0"}])
    p = b.plan(2, 1)
    assert p["upgrades"] == [{"deployment_id": "d3", "ecosystem": "plain", "package": "libz",
                              "version": "3.0.0"}]


# --- late exploit flags (L520-L525, D42, D44) ---------------------------------------------

def test_flag_since_sets_exploited_day(w):                               # L520, L523
    ok(w.advise("A1", day=2), 201)
    r = ok(w.flag("A1", 30, since=24))
    assert r == {"advisory": record(published=2, exploited=24)}
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["exploited_day"] == 24
    assert w.summary()["day"] == 30


@pytest.mark.parametrize("since,day", [(5, 5), (2, 9), (0, 0)])
def test_flag_since_bounds_ok(w, since, day):                            # L520, L522
    ok(w.advise("A1", day=0 if since == 0 else 2), 201)
    assert ok(w.flag("A1", day, since=since))["advisory"]["exploited_day"] == since


def test_flag_without_since_uses_day(w):                                 # L523
    ok(w.advise("A1", day=2), 201)
    assert ok(w.flag("A1", 7))["advisory"]["exploited_day"] == 7


@pytest.mark.parametrize("since", [-1, 10, 1.0, 3.5, "3", True, False, None, [3], {"d": 3}])
def test_flag_since_invalid_422(w, since):                               # L521, D42
    ok(w.advise("A1", day=0), 201)
    err(w.flag("A1", 9, since=since), 422, "validation_failed")
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["exploited_day"] is None


def test_flag_other_field_422(w):                                        # L053
    ok(w.advise("A1", day=0), 201)
    err(w.feed.post("/advisories/A1/exploited", {"day": 3, "since": 1, "until": 2}), 422,
        "validation_failed")


def test_flag_since_before_publication_409(w):                           # L522
    ok(w.advise("A1", day=5), 201)
    err(w.flag("A1", 9, since=4), 409, "before_publication")
    err(w.flag("A1", 9, since=0), 409, "before_publication")
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["exploited_day"] is None
    ok(w.release("libz", "1.0.0", 5), 201)            # the refusal did not raise the day
    assert ok(w.flag("A1", 9, since=5))["advisory"]["exploited_day"] == 5


def test_flag_refusal_order(w):                                          # D44, D42, L055
    ok(w.advise("A1", day=5), 201)
    ok(w.flag("A1", 6))
    err(w.flag("A1", 7, since=1), 409, "already_exploited")   # not before_publication
    err(w.flag("A1", 7, since=8), 422, "validation_failed")   # body first
    err(w.flag("nope", 7, since=8), 404, "not_found")         # path before body
    err(w.flag("A1", 5, since=5), 409, "stale_time")          # stale before state
    err(w.flag("A1", 5, since=9), 422, "validation_failed")   # body before stale


def test_flag_since_replay(w):                                           # L172, L174
    ok(w.advise("A1", day=0), 201)
    k = h.new_key()
    first = ok(w.flag("A1", 8, since=3, key=k))
    again = w.flag("A1", 8, since=3, key=k)
    assert again.status_code == 200 and again.json() == first
    err(w.flag("A1", 8, since=4, key=k), 409, "idempotency_key_reuse")
    err(w.flag("A1", 8, key=k), 409, "idempotency_key_reuse")


def test_late_flag_rewrites_the_past(b):                                 # L525, L538, L160
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d1", {"libz": "1.0.0"}, 1)                                   # crit 3
    b.rel("zz", "1.0.0", day=10)
    before = b.w.summary(as_of=6)
    assert before["exploited_open"] == 0 and before["risk"] == 150
    b.flag("A1", 12, since=5)
    s4 = b.w.summary(as_of=4)
    assert (s4["exploited_open"], s4["risk"]) == (0, 150)
    s6 = b.w.summary(as_of=6)
    assert s6["exploited_open"] == 1 and s6["risk"] == 1500, "L538 no stale cache"
    assert b.w.exposures(as_of=5)[0]["exploited"] is True
    assert b.w.exposures(as_of=4)[0]["exploited"] is False
    assert b.w.exposures()[0]["exploited"] is True
    b.compare_all()


def test_flag_since_equals_day_as_before(b):                             # L523
    b.adv("A1", ranges=R12, severity=50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.flag("A1", 4, since=4)
    assert b.w.exposures(as_of=3)[0]["exploited"] is False
    assert b.w.exposures(as_of=4)[0]["exploited"] is True
    b.compare_all()


def test_flag_on_unpublished_window_since_publication_day(b):            # L522, L525
    b.scan("d3", {"libz": "1.0.0"}, 0)
    b.adv("A1", ranges=R12, severity=50, day=3)
    b.flag("A1", 8, since=3)
    assert b.w.exposures(as_of=2) == []
    assert b.w.exposures(as_of=3)[0]["exploited"] is True
    b.compare_all()

"""§6–§9 and §11: releases, advisories, scans, deployments, changes, exposures, summary."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok


# --- §6 releases ------------------------------------------------------------------------

def test_release_created_and_duplicate(w):                            # L090, L092
    assert ok(w.release("libz", "1.2.0", 0), 201) == {
        "release": {"ecosystem": "plain", "package": "libz", "version": "1.2.0", "day": 0,
                    "requires": []}}  # S3: L407
    err(w.release("libz", "1.2.0", 0), 409, "already_released")
    err(w.release("libz", "1.2.0", 3), 409, "already_released")
    ok(w.release("libx", "1.2.0", 3), 201)                       # same version, other package


def test_package_exists_once_released(w):                             # L091, L113
    err(w.scan("d1", 0, {"libz": "1.0.0"}), 409, "unknown_release")
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}), 200)
    err(w.scan("d1", 0, {"libz": "1.0.1"}), 409, "unknown_release")
    err(w.scan("d1", 0, {"libz": "1.0.0", "libq": "1.0.0"}), 409, "unknown_release")
    # the refused scan left the previous one in place (L001)
    assert w.deployment("d1")["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]


# --- §7 advisories ----------------------------------------------------------------------

def test_advisory_created_echo_and_get(w):                            # L100, L105, L108
    body = {"advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"},
                       {"introduced": None, "fixed": "0.5.0"},
                       {"introduced": "3.0.0", "fixed": None}],
            "severity": 75, "likelihood": 120, "day": 3}
    r = ok(w.feed.post("/advisories", body), 201)
    want = {"advisory": {"advisory_id": "A1", "ecosystem": "plain", "package": "libz", "ranges": body["ranges"],
                         "severity": 75, "likelihood": 120, "published_day": 3,
                         "exploited_day": None, "amended_day": None,
                         "withdrawn_day": None}}  # S4: L511, L512
    assert r == want
    assert ok(w.ops.get("/advisories/A1")) == want


def test_advisory_without_release_and_duplicate(w):                   # L103, L104
    ok(w.advise("A1", package="never-released"), 201)
    err(w.advise("A1", package="libz"), 409, "already_exists")
    err(w.advise("A1", package="never-released", day=4), 409, "already_exists")


def test_exploited_flag(w):                                           # L106, L107, L108
    ok(w.advise("A1", day=2), 201)
    r = ok(w.flag("A1", 9), 200)
    assert r["advisory"]["exploited_day"] == 9
    assert r["advisory"]["published_day"] == 2
    assert r["advisory"]["advisory_id"] == "A1" and r["advisory"]["severity"] == 50
    err(w.flag("A1", 9), 409, "already_exploited")
    err(w.flag("A1", 10), 409, "already_exploited")
    assert ok(w.ops.get("/advisories/A1"))["advisory"]["exploited_day"] == 9
    err(w.flag("A1", 8), 409, "stale_time")
    err(w.flag("nope", 10), 404, "not_found")


def test_publication_opens_exposures(w):                              # L109, L131
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.scan("d1", 1, {"libz": "1.0.0"}), 200)
    ok(w.scan("d2", 1, {"libz": "2.0.0"}), 200)
    ok(w.scan("d3", 1, {"libz": "1.0.0"}), 200)
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}], severity=75, day=5),
       201)
    ex = w.exposures()
    assert ex == [
        {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz", "version": "1.0.0",
         "opened_day": 5, "fix_by": 35, "exploited": False, "overdue": False, "via": ["libz"], "accepted_until": None},  # S3: L411, S4: L566
        {"deployment_id": "d3", "advisory_id": "A1", "ecosystem": "plain", "package": "libz", "version": "1.0.0",
         "opened_day": 5, "fix_by": 35, "exploited": False, "overdue": False, "via": ["libz"], "accepted_until": None},  # S3: L411, S4: L566
    ]


# --- §8 scans, deployments, changes --------------------------------------------------------

def test_deployment_record_before_and_after_scan(w):                  # L114, L116, L121
    assert w.deployment("d2") == {"deployment_id": "d2", "team_id": "t2", "criticality": 5,
                                  "windows": [0, 3], "packages": [], "last_scan_day": None}
    w.ok_release("libz", "1.0.0")
    w.ok_release("a-b", "0.1.0")
    w.ok_release("a1", "0.2.0")
    w.ok_release("a", "3.0.0")
    r = ok(w.scan("d2", 4, {"libz": "1.0.0", "a1": "0.2.0", "a": "3.0.0", "a-b": "0.1.0"}))
    want = {"deployment_id": "d2", "team_id": "t2", "criticality": 5, "windows": [0, 3],
            "packages": [{"ecosystem": "plain", "package": "a", "version": "3.0.0"},
                         {"ecosystem": "plain", "package": "a-b", "version": "0.1.0"},
                         {"ecosystem": "plain", "package": "a1", "version": "0.2.0"},
                         {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}],
            "last_scan_day": 4}
    assert r == {"deployment": want}
    assert w.deployment("d2") == want
    assert w.deployment("d2", w.t2) == want


def test_scan_replaces_and_empty_runs_nothing(w):                     # L111, L001
    w.ok_release("libz", "1.0.0", "1.1.0")
    w.ok_release("libq", "1.0.0")
    ok(w.scan("d1", 1, {"libz": "1.0.0", "libq": "1.0.0"}))
    ok(w.scan("d1", 2, {"libz": "1.1.0"}))
    assert w.deployment("d1")["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.1.0"}]
    r = ok(w.scan("d1", 3, {}))
    assert r["deployment"]["packages"] == [] and r["deployment"]["last_scan_day"] == 3


def test_scan_duplicate_package_422(w):                               # L112
    w.ok_release("libz", "1.0.0", "1.1.0")
    body = {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"},
                                   {"package": "libz", "version": "1.1.0"}]}
    err(w.scanner.post("/deployments/d1/scans", body), 422, "validation_failed")
    body["packages"][1]["version"] = "1.0.0"
    err(w.scanner.post("/deployments/d1/scans", body), 422, "validation_failed")
    # duplicates are a body error, before unknown_release
    body = {"day": 0, "packages": [{"package": "zz", "version": "1.0.0"},
                                   {"package": "zz", "version": "1.0.0"}]}
    err(w.scanner.post("/deployments/d1/scans", body), 422, "validation_failed")


def test_change_validation(w):                                        # L117, L118
    err(w.change("d1", 0), 422, "validation_failed")
    for crit in (0, 6, 2.5, True, "2", None):
        err(w.change("d1", 0, criticality=crit), 422, "validation_failed")
    for win in ([], [7], [-1], [2, 2], None, 1, ["1"], [False]):
        err(w.change("d1", 0, windows=win), 422, "validation_failed")
    err(w.change("d1", 0, criticality=2, windows=[]), 422, "validation_failed")
    assert w.deployment("d1")["criticality"] == 3


def test_change_applies_and_sorts_windows(w):                         # L117, L119, L121
    r = ok(w.change("d1", 20, criticality=5, windows=[4, 1]))
    assert r == {"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 5,
                                "windows": [1, 4], "packages": [], "last_scan_day": None}}
    r = ok(w.change("d1", 20, windows=[6]))
    assert r["deployment"]["criticality"] == 5 and r["deployment"]["windows"] == [6]
    r = ok(w.change("d1", 21, criticality=1))
    assert r["deployment"]["windows"] == [6] and r["deployment"]["criticality"] == 1
    assert w.deployment("d1", w.t1)["criticality"] == 1
    err(w.change("d1", 19, criticality=2), 409, "stale_time")


def test_change_does_not_move_fix_by_but_changes_weight(w):           # L119, L120, L161
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    ok(w.advise("A1", severity=80, day=2), 201)
    ex = w.exposures()[0]
    assert (ex["opened_day"], ex["fix_by"]) == (2, 32)
    assert w.summary()["risk"] == 3 * 80
    ok(w.change("d1", 5, criticality=5, windows=[2]))
    ex2 = w.exposures()[0]
    assert (ex2["opened_day"], ex2["fix_by"]) == (2, 32)
    assert w.summary()["risk"] == 5 * 80


# --- §9 exposures ---------------------------------------------------------------------------

@pytest.mark.parametrize("severity,days", [
    (100, 7), (90, 7), (89, 30), (70, 30), (69, 90), (40, 90), (39, 180), (0, 180)])
def test_fix_by_tiers(w, severity, days):                             # L136
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("A1", severity=severity, day=3), 201)
    ok(w.scan("d1", 11, {"libz": "1.0.0"}))
    ex = w.exposures()
    assert len(ex) == 1
    assert ex[0]["opened_day"] == 11 and ex[0]["fix_by"] == 11 + days


def test_exposure_close_and_reopen_is_new(w):                         # L131, L132, L009
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1", severity=95), 201)                         # range 1.0.0..2.0.0
    ok(w.scan("d1", 1, {"libz": "1.0.0"}))
    assert [(e["opened_day"], e["fix_by"]) for e in w.exposures()] == [(1, 8)]
    ok(w.scan("d1", 4, {"libz": "2.0.0"}))
    assert w.exposures() == []
    ok(w.scan("d1", 6, {"libz": "1.0.0"}))
    assert [(e["opened_day"], e["fix_by"]) for e in w.exposures()] == [(6, 13)]
    ok(w.scan("d1", 7, {}))                                      # removing the package closes
    assert w.exposures() == []


def test_exposure_continues_within_range(w):                          # L133 (D4), L135
    w.ok_release("libz", "1.0.0", "1.5.0", "2.0.0")
    ok(w.advise("A1", severity=50, day=0), 201)
    ok(w.scan("d1", 1, {"libz": "1.0.0"}))
    ok(w.scan("d1", 3, {"libz": "1.5.0"}))
    ok(w.scan("d1", 4, {"libz": "1.5.0"}))
    ex = w.exposures()
    assert len(ex) == 1
    assert (ex[0]["opened_day"], ex[0]["fix_by"], ex[0]["version"]) == (1, 91, "1.5.0")


def test_exposure_opened_and_closed_same_day(w):                      # L131 (D8)
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1"), 201)
    ok(w.scan("d1", 2, {"libz": "1.0.0"}))
    ok(w.scan("d1", 2, {"libz": "2.0.0"}))
    assert w.exposures() == []
    assert w.summary()["open_exposures"] == 0


def test_exploited_and_overdue_flags(w):                              # L137, L138
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("A1", severity=95, day=0), 201)                  # fix_by = opened + 7
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    e = w.exposures()[0]
    assert e["exploited"] is False and e["overdue"] is False and e["fix_by"] == 7
    ok(w.flag("A1", 3), 200)
    assert w.exposures()[0]["exploited"] is True
    ok(w.release("libz", "1.0.1", 7), 201)                       # day 7 == fix_by: not overdue
    assert w.exposures()[0]["overdue"] is False
    ok(w.release("libz", "1.0.2", 8), 201)                       # day 8 > fix_by: overdue
    assert w.exposures()[0]["overdue"] is True


def test_exposures_order_is_string_order(w):                          # L139, L043
    ok(w.release("libz", "1.0.0"), 201)
    for a in ("B", "A10", "A2", "a"):
        ok(w.advise(a), 201)
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {"libz": "1.0.0"}))
    got = [(e["deployment_id"], e["advisory_id"]) for e in w.exposures()]
    deps, advs = ["d1", "d10", "d2", "d3"], ["A10", "A2", "B", "a"]
    assert got == [(d, a) for d in deps for a in advs]


def test_team_sees_only_own_exposures(w):                             # L140, L141, L144
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("A1"), 201)
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {"libz": "1.0.0"}))
    assert [e["deployment_id"] for e in w.exposures(w.t1)] == ["d1", "d3"]
    assert [e["deployment_id"] for e in w.exposures(w.t2)] == ["d10", "d2"]
    assert [e["deployment_id"] for e in w.exposures(w.t1, deployment_id="d3")] == ["d3"]
    assert [e["deployment_id"] for e in w.exposures(deployment_id="d2")] == ["d2"]
    err(w.t1.get("/exposures", params={"deployment_id": "d2"}), 404, "not_found")
    err(w.ops.get("/exposures", params={"deployment_id": "nope"}), 404, "not_found")
    assert ok(w.ops.get("/exposures", params={"deployment_id": "d1"}))["has_more"] is False


def test_exposures_paging(w):                                         # L142, L143, L146
    ok(w.release("libz", "1.0.0"), 201)
    advs = [f"A{i:03d}" for i in range(60)]
    for a in advs:
        ok(w.advise(a), 201)
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {"libz": "1.0.0"}))
    every = [(d, a) for d in ["d1", "d10", "d2", "d3"] for a in advs]          # 240
    page = ok(w.ops.get("/exposures"))
    assert len(page["exposures"]) == 100 and page["has_more"] is True         # default 100
    assert [(e["deployment_id"], e["advisory_id"]) for e in page["exposures"]] == every[:100]
    page = ok(w.ops.get("/exposures", params={"limit": 500}))
    assert len(page["exposures"]) == 240 and page["has_more"] is False
    page = ok(w.ops.get("/exposures", params={"limit": 240}))
    assert page["has_more"] is False                                            # exact fit
    page = ok(w.ops.get("/exposures", params={"limit": 239}))
    assert page["has_more"] is True
    page = ok(w.ops.get("/exposures", params={"limit": 1, "after": "d10/A059"}))
    assert [(e["deployment_id"], e["advisory_id"]) for e in page["exposures"]] == [("d2",
                                                                                    "A000")]
    # `after` a pair that does not exist
    page = ok(w.ops.get("/exposures", params={"limit": 2, "after": "d10/A0595"}))
    assert [(e["deployment_id"], e["advisory_id"]) for e in page["exposures"]] == [
        ("d2", "A000"), ("d2", "A001")]
    page = ok(w.ops.get("/exposures", params={"after": "d0/Z"}))
    assert page["exposures"][0]["deployment_id"] == "d1"
    page = ok(w.ops.get("/exposures", params={"after": "d3/A059"}))
    assert page == {"exposures": [], "has_more": False}
    page = ok(w.ops.get("/exposures", params={"after": "zz/A"}))
    assert page == {"exposures": [], "has_more": False}
    # after combined with deployment filter
    page = ok(w.ops.get("/exposures", params={"deployment_id": "d2", "after": "d2/A057"}))
    assert [e["advisory_id"] for e in page["exposures"]] == ["A058", "A059"]
    # full walk with limit 7
    walked, after = [], None
    while True:
        q = {"limit": 7, **({"after": after} if after else {})}
        page = ok(w.ops.get("/exposures", params=q))
        walked += [(e["deployment_id"], e["advisory_id"]) for e in page["exposures"]]
        if not page["has_more"]:
            break
        after = "/".join(walked[-1])
    assert walked == every


@pytest.mark.parametrize("params", [
    {"limit": "0"}, {"limit": "501"}, {"limit": "-1"}, {"limit": "abc"}, {"limit": "1.5"},
    {"limit": ""}, {"after": "abc"}, {"after": "a/b/c"}, {"after": "/A1"}, {"after": "d1/"},
    {"after": ""}, {"after": "d 1/A1"}, {"after": "d1/A#"}, {"bogus": "1"},
    [("limit", "5"), ("limit", "6")],
])
def test_exposures_query_validation(w, params):                       # L145 (D5)
    err(w.ops.get("/exposures", params=params), 422, "validation_failed")


def test_exposures_limit_bounds_ok(w):                                # L142
    ok(w.ops.get("/exposures", params={"limit": "1"}))
    ok(w.ops.get("/exposures", params={"limit": "500"}))


# --- §11 summary --------------------------------------------------------------------------

def test_summary_arithmetic(w):                                       # L160–L164
    w.ok_release("libz", "1.0.0")
    w.ok_release("libq", "1.0.0")
    ok(w.advise("HI", package="libz", severity=95, day=0), 201)   # fix_by 0+7 when opened day0
    ok(w.advise("LO", package="libq", severity=30, day=0), 201)   # fix_by +180
    ok(w.scan("d1", 0, {"libz": "1.0.0", "libq": "1.0.0"}))       # crit 3
    ok(w.scan("d2", 0, {"libz": "1.0.0"}))                        # crit 5
    s = w.summary()
    assert s == {"day": 0, "open_exposures": 3, "overdue": 0, "exploited_open": 0,
                 "risk": 3 * 95 + 3 * 30 + 5 * 95}
    ok(w.flag("HI", 4), 200)
    s = w.summary()
    assert s == {"day": 4, "open_exposures": 3, "overdue": 0, "exploited_open": 2,
                 "risk": 3 * 95 * 10 + 3 * 30 + 5 * 95 * 10}
    ok(w.release("libz", "9.0.0", 8), 201)                         # day 8 > fix_by 7
    s = w.summary()
    assert s == {"day": 8, "open_exposures": 3, "overdue": 2, "exploited_open": 2,
                 "risk": 3 * 95 * 50 + 3 * 30 + 5 * 95 * 50}
    ok(w.change("d2", 9, criticality=1))
    assert w.summary()["risk"] == 3 * 95 * 50 + 3 * 30 + 1 * 95 * 50
    ok(w.scan("d1", 10, {"libq": "1.0.0"}))
    assert w.summary() == {"day": 10, "open_exposures": 2, "overdue": 1, "exploited_open": 1,
                           "risk": 3 * 30 + 95 * 50}


def test_summary_severity_zero(w):                                    # L160
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.advise("Z", severity=0), 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    s = w.summary()
    assert s["open_exposures"] == 1 and s["risk"] == 0


def test_summary_exact_big_arithmetic(w):                             # L011
    body = {"teams": [{"team_id": "t", "token": "tt"}],
            "deployments": [{"deployment_id": f"x{i:03d}", "team_id": "t", "criticality": 5,
                             "windows": [0]} for i in range(30)],
            "feed_token": h.FEED, "scanner_token": h.SCANNER, "ops_token": h.OPS}
    ww = h.World(body)
    try:
        ok(ww.release("libz", "1.0.0"), 201)
        for i in range(20):
            ok(ww.advise(f"A{i:02d}", severity=100, day=0), 201)
            ok(ww.flag(f"A{i:02d}", 0), 200)
        for i in range(30):
            ok(ww.scan(f"x{i:03d}", 0, {"libz": "1.0.0"}))
        ok(ww.release("libz", "1.0.1", 100), 201)
        s = ww.summary()
        assert s["risk"] == 30 * 20 * 5 * 100 * 10 * 5 and s["overdue"] == 600
        assert isinstance(s["risk"], int)
    finally:
        ww.close()

"""Core behaviour, in process: one test per ledger rule or a small group of them."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import FEED, OPS, SCANNER, Client, code, fleet_body  # noqa: E402  pylint: disable=wrong-import-position


@pytest.fixture
def c(tmp_path):
    """A freshly reset service."""
    client = Client(tmp_path / "data")
    assert client.reset()[0] == 204
    return client


def libz(c, *versions):
    """Release libz versions on day 0."""
    for version in versions or ("1.0.0", "1.1.0", "1.2.0"):
        assert c.release(version)[0] == 201


# --- §3 versions, ranges, names ---------------------------------------------------------

@pytest.mark.parametrize("text", ["01.0.0", "1.0", "1.0.0.0", "v1.0.0", " 1.0.0", "1.0.0 ",
                                  "1.0.0-rc1", "1234567890.0.0", "+1.0.0", "1.0.0\n",
                                  "١.0.0", "", "1..0", 100, None, True, ["1.0.0"]])
def test_bad_versions_are_422(c, text):  # L035 L037
    status, answer = c.post("/releases", FEED, {"package": "libz", "version": text, "day": 0})
    assert (status, code(answer)) == (422, "validation_failed")


def test_largest_components_are_versions(c):  # L035
    assert c.release("999999999.0.0")[0] == 201
    assert c.release("0.0.0")[0] == 201


def test_versions_compare_as_numbers(c):  # L036 L093
    for version in ("1.10.0", "1.9.0", "1.2.0"):
        assert c.release(version)[0] == 201
    c.advise(ranges=[{"introduced": "1.0.0", "fixed": "1.10.0"}])
    c.scan("d1", libz="1.2.0")
    status, answer = c.plan(0, 5)
    assert answer["plan"]["upgrades"] == [{"deployment_id": "d1", "ecosystem": "plain", "package": "libz",
                                           "version": "1.10.0"}]


@pytest.mark.parametrize("ranges", [
    [], [{"introduced": "1.0.0"}], [{"introduced": "1.0.0", "fixed": "1.2.0", "x": 1}],
    [{"introduced": "1.2.0", "fixed": "1.2.0"}], [{"introduced": "1.3.0", "fixed": "1.2.0"}],
    [{"introduced": None, "fixed": "1.2"}], [{"introduced": None, "fixed": None}] * 11,
    "1.0.0", [None]])
def test_bad_ranges_are_422(c, ranges):  # L038 L040 L101
    assert code(c.advise(ranges=ranges)[1]) == "validation_failed"


def test_open_ranges_are_valid(c):  # L039 D3
    libz(c, "1.0.0")
    assert c.advise(ranges=[{"introduced": None, "fixed": None}])[0] == 201
    c.scan("d1", libz="1.0.0")
    assert len(c.exposures()) == 1


@pytest.mark.parametrize("name", ["Libz", "-libz", "lib_z", "a" * 65, "", "lib z", 5])
def test_bad_package_names(c, name):  # L041
    status, _ = c.post("/releases", FEED, {"package": name, "version": "1.0.0", "day": 0})
    assert status == 422


@pytest.mark.parametrize("advisory_id", ["", "a/b", "a b", "x" * 65, "é", 7])
def test_bad_ids(c, advisory_id):  # L042
    assert c.advise(advisory_id=advisory_id)[0] == 422


# --- §3 days -----------------------------------------------------------------------------

@pytest.mark.parametrize("day", [-1, 1.0, True, "1", None])
def test_bad_days(c, day):  # L030
    status, _ = c.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": day})
    assert status == 422


def test_stale_time_changes_nothing_and_equal_day_is_fine(c):  # L032 L033
    assert c.release("1.0.0", day=5)[0] == 201
    assert c.release("1.1.0", day=5)[0] == 201
    status, answer = c.release("1.2.0", day=4)
    assert (status, code(answer)) == (409, "stale_time")
    assert c.release("1.2.0", day=5)[0] == 201      # nothing was released by the refusal


def test_a_refusal_does_not_raise_the_day(c):  # L033
    c.release("1.0.0", day=1)
    assert c.release("1.0.0", day=9)[0] == 409
    assert c.get("/summary", OPS)[1]["day"] == 1
    assert c.release("1.1.0", day=2)[0] == 201


# --- §4 runtime contract -----------------------------------------------------------------

def test_health_needs_no_token(c):  # L050
    assert c.call("GET", "/health")[0] == 200


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1]", b"null", b'{"package": NaN}',
                                 b"\xff"])
def test_malformed_bodies(c, raw):  # L052
    status, answer = c.call("POST", "/releases", FEED, raw=raw, key="k")
    assert (status, code(answer)) == (422, "validation_failed")


def test_unnamed_fields(c):  # L053
    assert c.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0,
                                      "extra": 1})[0] == 422
    assert c.scan("d1", libz="1.0.0")[0] == 409            # (not released; no extra field)
    status, _ = c.post("/deployments/d1/scans", SCANNER,
                       {"day": 0, "packages": [{"package": "libz", "version": "1.0.0",
                                                "x": 1}]})
    assert status == 422


def test_check_order(c):  # L055
    # token before everything
    assert c.post("/deployments/nope/scans", "bad", {"x": 1})[0] == 401
    # permission before path ids
    assert c.post("/deployments/nope/scans", FEED, {"x": 1})[0] == 403
    # path ids before body
    assert c.post("/deployments/nope/scans", SCANNER, {"x": 1})[0] == 404
    # body before key
    assert c.call("POST", "/releases", FEED, body={"x": 1}, key=False)[0] == 422
    # key before stale_time
    c.release("1.0.0", day=3)
    assert c.call("POST", "/releases", FEED, body={"package": "libz", "version": "1.1.0",
                                                   "day": 1}, key=False)[0] == 422
    # stale_time before state
    status, answer = c.release("1.0.0", day=1)
    assert code(answer) == "stale_time"


@pytest.mark.parametrize("change", [
    lambda b: b.pop("ops_token"),
    lambda b: b.update(extra=1),
    lambda b: b["teams"].append({"team_id": "t1", "token": "other"}),
    lambda b: b["teams"].append({"team_id": "t3", "token": "feed-token"}),
    lambda b: b.update(ops_token=""),
    lambda b: b["deployments"][0].update(criticality=0),
    lambda b: b["deployments"][0].update(criticality=6),
    lambda b: b["deployments"][0].update(windows=[]),
    lambda b: b["deployments"][0].update(windows=[7]),
    lambda b: b["deployments"][0].update(windows=[1, 1]),
    lambda b: b["deployments"][0].update(team_id="t9"),
    lambda b: b["deployments"].append(dict(b["deployments"][0])),
    lambda b: b["teams"][0].update(extra=True),
])
def test_bad_resets_change_nothing(c, change):  # L057-L062
    libz(c, "1.0.0")
    body = fleet_body()
    change(body)
    status, answer = c.reset(body)
    assert (status, code(answer)) == (422, "validation_failed")
    assert c.release("1.0.0")[0] == 409             # the earlier state is still there


def test_reset_clears_everything(c):  # L056 L063
    libz(c, "1.0.0")
    c.advise()
    c.scan("d1", day=4, libz="1.0.0")
    c.post("/tokens", OPS, {"role": "feed", "token": "f2", "day": 4})
    assert c.reset()[0] == 204
    assert c.get("/summary", OPS)[1] == {"day": 0, "open_exposures": 0, "overdue": 0,
                                         "exploited_open": 0, "risk": 0}
    assert c.release("1.0.0")[0] == 201             # feed's reset token works again
    assert c.get("/advisories/A1", OPS)[0] == 404


def test_unknown_path_is_404(c):
    assert c.get("/nope", OPS)[0] == 404


# --- §5 callers --------------------------------------------------------------------------

def test_tokens_and_permissions(c):  # L070-L077
    assert c.call("GET", "/summary")[0] == 401
    assert c.get("/summary", "unknown")[0] == 401
    assert c.get("/summary", FEED)[0] == 403
    assert c.get("/summary", "team-t1")[0] == 403
    assert c.get("/advisories/A1", SCANNER)[0] == 403
    assert c.post("/plans", FEED, {"day": 0, "slots": 1})[0] == 403
    assert c.post("/releases", OPS, {"package": "libz", "version": "1.0.0", "day": 0})[0] == 403
    assert c.get("/deployments/d1", "team-t1")[0] == 200
    assert c.get("/deployments/d1", "team-t2")[0] == 404
    assert c.get("/deployments/d1", FEED)[0] == 403
    assert c.get("/exposures", SCANNER)[0] == 403


def test_new_token(c):  # L078-L083 D1
    status, answer = c.post("/tokens", OPS, {"role": "feed", "token": "f2", "day": 2})
    assert (status, answer) == (200, {"token": {"role": "feed", "day": 2}})
    assert c.release("1.0.0")[0] == 401
    assert c.post("/releases", "f2", {"package": "libz", "version": "1.0.0", "day": 2})[0] == 201
    status, answer = c.post("/tokens", OPS, {"team_id": "t1", "token": "t1-new", "day": 2})
    assert answer == {"token": {"team_id": "t1", "day": 2}}
    assert c.get("/deployments/d1", "t1-new")[0] == 200
    assert c.get("/deployments/d1", "team-t1")[0] == 401


@pytest.mark.parametrize("body", [
    {"token": "x", "day": 0}, {"role": "feed", "team_id": "t1", "token": "x", "day": 0},
    {"role": "ops", "token": "x", "day": 0}, {"role": "feed", "token": "", "day": 0},
    {"feed": "x", "day": 0}, {"role": "feed", "token": "x"}])
def test_bad_token_bodies(c, body):  # L079
    assert c.post("/tokens", OPS, body)[0] == 422


def test_token_refusals(c):  # L080 L081
    assert code(c.post("/tokens", OPS, {"team_id": "t9", "token": "x", "day": 0})[1]) == \
        "not_found"
    for taken in (OPS, FEED, "team-t2"):
        assert code(c.post("/tokens", OPS, {"role": "scanner", "token": taken,
                                            "day": 0})[1]) == "token_taken"
    c.post("/tokens", OPS, {"role": "feed", "token": "f2", "day": 0})
    assert code(c.post("/tokens", OPS, {"role": "scanner", "token": FEED,
                                        "day": 0})[1]) == "token_taken"   # held before


# --- §6–§8 ---------------------------------------------------------------------------------

def test_releases(c):  # L090 L092
    assert c.release("1.0.0", day=2) == (201, {"release": {"ecosystem": "plain", "package": "libz",
                                                          "version": "1.0.0", "day": 2}})
    assert code(c.release("1.0.0", day=2)[1]) == "already_released"


def test_advisories(c):  # L100-L108
    status, answer = c.advise(day=3)                 # no release of libz needed
    assert status == 201
    assert answer["advisory"] == {"advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                                  "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                                  "severity": 75, "likelihood": 100, "published_day": 3,
                                  "exploited_day": None}
    assert code(c.advise(day=3)[1]) == "already_exists"
    assert c.advise("A2", severity=101)[0] == 422
    assert c.advise("A2", likelihood=1001)[0] == 422
    status, answer = c.post("/advisories/A1/exploited", FEED, {"day": 9})
    assert status == 200 and answer["advisory"]["exploited_day"] == 9
    assert code(c.post("/advisories/A1/exploited", FEED, {"day": 9})[1]) == "already_exploited"
    assert c.post("/advisories/A9/exploited", FEED, {"day": 9})[0] == 404
    assert c.get("/advisories/A1", OPS)[1]["advisory"]["exploited_day"] == 9
    assert c.get("/advisories/A9", OPS)[0] == 404


def test_scans(c):  # L110-L116
    libz(c, "1.0.0")
    c.release("2.0.0", package="abc")
    status, answer = c.get("/deployments/d2", OPS)
    assert answer["deployment"] == {"deployment_id": "d2", "team_id": "t2", "criticality": 5,
                                    "windows": [0, 3], "packages": [], "last_scan_day": None}
    status, answer = c.scan("d2", day=4, libz="1.0.0", abc="2.0.0")
    assert status == 200
    assert answer["deployment"]["packages"] == [
        {"ecosystem": "plain", "package": "abc", "version": "2.0.0"},
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    assert answer["deployment"]["last_scan_day"] == 4
    assert code(c.scan("d2", day=4, libz="1.1.0")[1]) == "unknown_release"
    assert c.get("/deployments/d2", OPS)[1]["deployment"]["packages"][1]["version"] == "1.0.0"
    twice = {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}] * 2}
    assert c.post("/deployments/d2/scans", SCANNER, twice)[0] == 422
    assert c.scan("d2", day=5)[1]["deployment"]["packages"] == []


def test_changes(c):  # L117-L121
    status, answer = c.post("/deployments/d1/changes", OPS, {"day": 2, "windows": [4, 1]})
    assert status == 200 and answer["deployment"]["windows"] == [1, 4]
    assert answer["deployment"]["criticality"] == 3
    assert c.post("/deployments/d1/changes", OPS, {"day": 2})[0] == 422
    assert c.post("/deployments/d1/changes", OPS, {"day": 2, "criticality": 9})[0] == 422
    assert c.post("/deployments/d9/changes", OPS, {"day": 2, "criticality": 2})[0] == 404


# --- §9 exposures -------------------------------------------------------------------------

def test_exposure_lifecycle(c):  # L002 L109 L131-L138
    libz(c)
    c.scan("d1", day=1, libz="1.0.0")
    c.advise(day=2, severity=95)                   # publication opens it, fix_by +7
    rows = c.exposures()
    assert rows == [{"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain",
                     "package": "libz", "version": "1.0.0", "opened_day": 2, "fix_by": 9, "exploited": False,
                     "overdue": False}]
    c.scan("d1", day=5, libz="1.1.0")              # still inside: the same exposure (D4)
    assert c.exposures()[0]["version"] == "1.1.0"
    assert c.exposures()[0]["opened_day"] == 2
    c.post("/advisories/A1/exploited", FEED, {"day": 10})
    assert c.exposures()[0]["exploited"] is True and c.exposures()[0]["overdue"] is True
    c.scan("d1", day=11, libz="1.2.0")             # closes
    assert c.exposures() == []
    c.scan("d1", day=12, libz="1.0.0")             # holds again: a new exposure
    assert c.exposures()[0]["opened_day"] == 12 and c.exposures()[0]["fix_by"] == 19


@pytest.mark.parametrize("severity,days", [(100, 7), (90, 7), (89, 30), (70, 30), (69, 90),
                                           (40, 90), (39, 180), (0, 180)])
def test_fix_by_bands(c, severity, days):  # L136
    libz(c, "1.0.0")
    c.scan("d1", day=3, libz="1.0.0")
    c.advise(day=3, severity=severity)
    assert c.exposures()[0]["fix_by"] == 3 + days


def test_a_change_keeps_fix_by(c):  # L120
    libz(c, "1.0.0")
    c.scan("d1", libz="1.0.0")
    c.advise()
    c.post("/deployments/d1/changes", OPS, {"day": 20, "criticality": 5})
    assert c.exposures()[0]["fix_by"] == 30


def test_same_day_open_and_close(c):  # D8
    libz(c)
    c.advise()
    c.scan("d1", libz="1.0.0")
    c.scan("d1", libz="1.2.0")
    assert c.exposures() == [] and c.get("/summary", OPS)[1]["risk"] == 0


def test_exposure_visibility_and_paging(c):  # L139-L146
    libz(c)
    for d in ("d1", "d2", "d3"):
        c.scan(d, libz="1.0.0")
    for a in ("A3", "A1", "A2"):
        c.advise(a)
    everything = c.exposures()
    assert [(e["deployment_id"], e["advisory_id"]) for e in everything] == [
        (d, a) for d in ("d1", "d2", "d3") for a in ("A1", "A2", "A3")]
    assert {e["deployment_id"] for e in c.exposures("team-t1")} == {"d1", "d3"}
    assert len(c.exposures(query="deployment_id=d2")) == 3
    assert c.get("/exposures", "team-t1", "deployment_id=d2")[0] == 404
    assert c.get("/exposures", OPS, "deployment_id=zz")[0] == 404
    status, page = c.get("/exposures", OPS, "limit=4")
    assert len(page["exposures"]) == 4 and page["has_more"] is True
    status, page = c.get("/exposures", OPS, "limit=4&after=d2/A1")
    assert [(e["deployment_id"], e["advisory_id"]) for e in page["exposures"]] == [
        ("d2", "A2"), ("d2", "A3"), ("d3", "A1"), ("d3", "A2")]
    assert page["has_more"] is True
    status, page = c.get("/exposures", OPS, "after=d2/A15")     # need not exist
    assert page["exposures"][0]["advisory_id"] == "A2" and page["has_more"] is False
    status, page = c.get("/exposures", OPS, "limit=5&after=d3/A1")
    assert len(page["exposures"]) == 2 and page["has_more"] is False
    for query in ("limit=0", "limit=501", "limit=x", "limit=1.5", "after=d1", "after=a/b/c",
                  "after=/A1", "other=1", "limit=1&limit=2"):
        assert c.get("/exposures", OPS, query)[0] == 422, query
    status, page = c.get("/exposures", OPS, "limit=500")
    assert status == 200


# --- §10 plans ------------------------------------------------------------------------------

def test_plans(c):  # L150-L155
    libz(c)
    c.advise()
    c.scan("d1", libz="1.0.0")
    c.scan("d2", libz="1.0.0")
    status, answer = c.plan(day=1, slots=5)        # day 1: only d3 has a window, runs nothing
    assert (status, answer) == (201, {"plan": {"day": 1, "slots": 5, "upgrades": []}})
    assert code(c.plan(day=1, slots=5)[1]) == "already_planned"
    status, answer = c.plan(day=7, slots=1)        # d2 has criticality 5: first
    assert answer["plan"]["upgrades"] == [{"deployment_id": "d2", "ecosystem": "plain", "package": "libz",
                                           "version": "1.2.0"}]
    assert c.get("/deployments/d2", OPS)[1]["deployment"]["packages"][0]["version"] == "1.0.0"
    assert c.plan(day=8, slots=1001)[0] == 422
    assert c.plan(day=8, slots=0)[1]["plan"]["upgrades"] == []


def test_plans_use_new_windows(c):  # L156
    libz(c)
    c.advise()
    c.scan("d1", libz="1.0.0")
    c.post("/deployments/d1/changes", OPS, {"day": 1, "windows": [1]})
    assert len(c.plan(day=1, slots=3)[1]["plan"]["upgrades"]) == 1


# --- §11 summary ----------------------------------------------------------------------------

def test_summary(c):  # L160-L164
    libz(c)
    c.advise(severity=95)                          # fix_by 7
    c.scan("d1", libz="1.0.0")                     # crit 3
    c.scan("d2", libz="1.0.0")                     # crit 5
    assert c.get("/summary", OPS)[1] == {"day": 0, "open_exposures": 2, "overdue": 0,
                                         "exploited_open": 0, "risk": 3 * 95 + 5 * 95}
    c.post("/advisories/A1/exploited", FEED, {"day": 8})
    c.post("/deployments/d2/changes", OPS, {"day": 8, "criticality": 1})
    assert c.get("/summary", OPS)[1] == {"day": 8, "open_exposures": 2, "overdue": 2,
                                         "exploited_open": 2,
                                         "risk": 3 * 95 * 50 + 1 * 95 * 50}


# --- §12 retries ----------------------------------------------------------------------------

def test_retries(c):  # L170-L175
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    assert c.post("/releases", FEED, body, key="r1")[0] == 201
    assert c.post("/releases", FEED, dict(reversed(list(body.items()))), key="r1") == \
        (201, {"release": {"ecosystem": "plain", **body}})                    # same parsed body (D7)
    assert code(c.post("/releases", FEED, {**body, "version": "1.1.0"}, key="r1")[1]) == \
        "idempotency_key_reuse"
    assert code(c.post("/advisories/A1/exploited", FEED, {"day": 0}, key="r1")[1]) in (
        "not_found",)                               # path id check comes first
    c.advise()
    assert code(c.post("/advisories/A1/exploited", FEED, {"day": 0}, key="r1")[1]) == \
        "idempotency_key_reuse"
    # a refusal is stored too
    assert code(c.post("/releases", FEED, body, key="r2")[1]) == "already_released"
    c.reset()
    c.release("1.1.0", day=0)
    assert c.reset()[0] == 204
    assert c.post("/releases", FEED, body, key="r2")[0] == 201    # keys gone after reset


def test_retries_before_stale_time_and_per_caller(c):  # L171 L175
    body = {"package": "libz", "version": "1.0.0", "day": 1}
    assert c.post("/releases", FEED, body, key="k")[0] == 201
    c.release("1.1.0", day=5)
    assert c.post("/releases", FEED, body, key="k")[0] == 201      # replayed, not stale
    c.post("/tokens", OPS, {"role": "feed", "token": "f2", "day": 5}, key="k")  # ops' own k
    assert c.post("/releases", "f2", body, key="k")[0] == 201      # keys follow the caller
    status, answer = c.post("/releases", "f2", {**body, "day": 5}, key="k")
    assert code(answer) == "idempotency_key_reuse"


def test_bad_keys(c):  # L170
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    assert c.call("POST", "/releases", FEED, body=body, key=False)[0] == 422
    assert c.call("POST", "/releases", FEED, body=body, key="")[0] == 422
    assert c.call("POST", "/releases", FEED, body=body, key="x" * 201)[0] == 422
    assert c.call("POST", "/releases", FEED, body=body, key="x" * 200)[0] == 201


# --- durability and transfer -----------------------------------------------------------------

def scenario(c):
    """Some history touching every kind of request."""
    libz(c)
    c.advise(severity=90)
    c.scan("d1", day=1, libz="1.0.0")
    c.scan("d2", day=1, libz="1.1.0")
    c.post("/tokens", OPS, {"team_id": "t2", "token": "t2-new", "day": 1})
    c.post("/advisories/A1/exploited", FEED, {"day": 2})
    c.post("/deployments/d2/changes", OPS, {"day": 3, "criticality": 2, "windows": [3]})
    assert c.post("/plans", OPS, {"day": 3, "slots": 2}, key="plan-3")[0] == 201
    c.release("1.0.0", day=4)                      # a stored refusal


def observe(c):
    """Everything a client can read."""
    return (c.get("/summary", OPS), c.get("/exposures", OPS),
            [c.get(f"/deployments/{d}", OPS) for d in ("d1", "d2", "d3")],
            c.get("/advisories/A1", OPS))


def test_restart_keeps_everything(c):  # L029 L176
    scenario(c)
    before = observe(c)
    first = c.post("/plans", OPS, {"day": 3, "slots": 2}, key="plan-3")
    c.restart()
    assert observe(c) == before
    assert c.post("/plans", OPS, {"day": 3, "slots": 2}, key="plan-3") == first
    assert c.get("/deployments/d2", "t2-new")[0] == 200
    assert code(c.release("1.0.0", day=2)[1]) == "stale_time"


def test_torn_last_line_is_dropped(c):  # L029
    scenario(c)
    before = observe(c)
    with open(c.service.log.path, "ab") as handle:
        handle.write(b'{"t":"req","c":"feed"')
    c.restart()
    assert observe(c) == before
    c.release("2.0.0", day=5)
    c.restart()
    assert c.release("2.0.0", day=5)[0] == 409


def test_export_import(c, tmp_path):  # L180-L186
    scenario(c)
    before = observe(c)
    status, document = c.call("GET", "/_test/export")
    assert status == 200
    other = Client(tmp_path / "other")
    assert other.call("POST", "/_test/import", body=document)[0] == 204
    assert observe(other) == before
    assert other.post("/plans", OPS, {"day": 3, "slots": 2}, key="plan-3") == \
        c.post("/plans", OPS, {"day": 3, "slots": 2}, key="plan-3")
    assert code(other.plan(day=3)[1]) == "already_planned"
    assert code(other.post("/tokens", OPS, {"role": "feed", "token": "team-t2",
                                            "day": 3})[1]) == "token_taken"
    other.restart()
    assert observe(other) == before


@pytest.mark.parametrize("tamper", [
    lambda d: d.update(digest="0" * 64),
    lambda d: d["records"][1]["b"].update(version="1.0.1"),
    lambda d: d.pop("records"),
    lambda d: d.update(format="other"),
])
def test_foreign_imports_change_nothing(c, tamper):  # L185
    scenario(c)
    status, document = c.call("GET", "/_test/export")
    tamper(document)
    other = Client(c.data_dir.parent / "other")
    other.reset()
    other.release("9.9.9")
    status, answer = other.call("POST", "/_test/import", body=document)
    assert (status, code(answer)) == (422, "validation_failed")
    assert other.release("9.9.9")[0] == 409
    for junk in ({}, [], {"teams": []}):
        assert other.call("POST", "/_test/import", body=junk)[0] == 422

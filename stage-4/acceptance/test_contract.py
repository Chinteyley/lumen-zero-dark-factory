"""§4 runtime contract, §5 callers and tokens, §3 grammar: L030–L083."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok


# --- §4 basics ---------------------------------------------------------------------------

def test_health(w):                                                   # L050, L064
    assert w.anon.get("/health").status_code == 200
    assert w.anon.get("/health", token="garbage").status_code == 200


def test_error_shape_and_unknown_path_id(w):                          # L051, L054
    err(w.ops.get("/deployments/nope"), 404, "not_found")
    err(w.ops.get("/advisories/nope"), 404, "not_found")
    err(w.scanner.post("/deployments/nope/scans", {"day": 0, "packages": []}), 404, "not_found")
    err(w.ops.post("/deployments/nope/changes", {"day": 0, "criticality": 2}), 404, "not_found")
    err(w.feed.post("/advisories/nope/exploited", {"day": 0}), 404, "not_found")


# --- §5 authentication / permission ------------------------------------------------------

PROTECTED = [
    ("POST", "/releases"), ("POST", "/advisories"), ("POST", "/advisories/A1/exploited"),
    ("POST", "/deployments/d1/scans"), ("POST", "/deployments/d1/changes"),
    ("POST", "/tokens"), ("POST", "/plans"), ("GET", "/deployments/d1"),
    ("GET", "/exposures"), ("GET", "/advisories/A1"), ("GET", "/summary"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
@pytest.mark.parametrize("auth", [None, "Bearer nope", "Basic ops-tok", "ops-tok", "Bearer", "Bearer  nope"])
def test_missing_or_unknown_token_is_401(w, method, path, auth):      # L070, L071
    headers = {"Idempotency-Key": h.new_key()}
    if auth is not None:
        headers["Authorization"] = auth
    if method == "GET":
        r = w.anon.http.get(path, headers=headers)
    else:
        r = w.anon.http.post(path, json={"day": 0}, headers=headers)
    err(r, 401, "unauthenticated")


ALLOWED = {
    # (method, path): set of callers allowed
    ("POST", "/releases"): {"feed"},
    ("POST", "/advisories"): {"feed"},
    ("POST", "/advisories/A1/exploited"): {"feed"},
    ("POST", "/deployments/d1/scans"): {"scanner"},
    ("POST", "/deployments/d1/changes"): {"ops"},
    ("POST", "/tokens"): {"ops"},
    ("POST", "/plans"): {"ops"},
    ("GET", "/deployments/d1"): {"ops", "t1"},
    ("GET", "/exposures"): {"ops", "t1", "t2"},
    ("GET", "/advisories/A1"): {"ops"},
    ("GET", "/summary"): {"ops"},
}


@pytest.mark.parametrize("method,path", sorted(ALLOWED))
def test_forbidden_callers_get_403(w, method, path):                  # L072–L076
    for name in ("feed", "scanner", "ops", "t1", "t2"):
        if name in ALLOWED[(method, path)]:
            continue
        if name == "t2" and path == "/deployments/d1":
            continue  # another team's deployment is 404, tested below
        caller = getattr(w, name)
        # a body that is invalid: permission is checked before the body (L055)
        r = caller.get(path) if method == "GET" else caller.post(path, {"bogus": True})
        err(r, 403, "forbidden")


def test_other_teams_deployment_is_404_not_403(w):                    # L077
    err(w.t2.get("/deployments/d1"), 404, "not_found")
    err(w.t1.get("/deployments/d2"), 404, "not_found")
    err(w.t1.get("/deployments/nope"), 404, "not_found")
    err(w.t2.get("/exposures", params={"deployment_id": "d1"}), 404, "not_found")
    assert w.deployment("d1", w.t1)["deployment_id"] == "d1"
    assert w.deployment("d2", w.t2)["deployment_id"] == "d2"


# --- §4 check order ----------------------------------------------------------------------

def test_order_token_before_everything(w):                            # L055
    err(w.anon.post("/releases", "not json", token="bad", key=None), 401, "unauthenticated")
    err(w.anon.post("/deployments/nope/scans", {"x": 1}, token="bad"), 401, "unauthenticated")


def test_order_permission_before_path_and_body(w):                    # L055
    err(w.feed.get("/deployments/nope"), 403, "forbidden")
    err(w.t1.post("/deployments/nope/changes", {"x": 1}), 403, "forbidden")
    err(w.scanner.post("/advisories/nope/exploited", {"x": 1}, key=None), 403, "forbidden")
    err(w.ops.post("/releases", {"x": 1}, key=None), 403, "forbidden")


def test_order_path_before_body_and_key(w):                           # L055
    err(w.scanner.post("/deployments/nope/scans", {"bogus": 1}), 404, "not_found")
    err(w.scanner.post("/deployments/nope/scans", {"day": 0, "packages": []}, key=None),
        404, "not_found")
    r = w.ops.post("/deployments/nope/changes", content="{{", key=None)
    err(r, 404, "not_found")
    err(w.feed.post("/advisories/nope/exploited", {"day": -5}), 404, "not_found")
    # another team's deployment with a bad query is still 404 for a team
    err(w.t2.get("/exposures", params={"deployment_id": "d1", "limit": "0"}), 404, "not_found")


def test_order_path_before_stale(w):                                  # L055
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.feed.post("/advisories/nope/exploited", {"day": 1}), 404, "not_found")
    err(w.scanner.post("/deployments/nope/scans", {"day": 1, "packages": []}), 404,
        "not_found")


def test_order_body_before_key_reuse(w):                              # L055, L174
    k = h.new_key()
    ok(w.release("libz", "1.0.0", 0, key=k), 201)
    # same key, invalid body: body check comes first -> 422, not 409 reuse
    err(w.feed.post("/releases", {"package": "libz", "version": "1.0", "day": 0}, key=k),
        422, "validation_failed")


def test_order_missing_key_before_stale(w):                           # L055, L170
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.feed.post("/releases", {"package": "libz", "version": "1.1.0", "day": 1}, key=None),
        422, "validation_failed")


def test_order_body_before_stale(w):                                  # L055
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.feed.post("/releases", {"package": "LIBZ", "version": "1.1.0", "day": 1}),
        422, "validation_failed")


def test_order_key_reuse_before_stale(w):                             # L055, L174
    k = h.new_key()
    ok(w.release("libz", "1.0.0", 5, key=k), 201)
    err(w.release("libz", "1.1.0", 1, key=k), 409, "idempotency_key_reuse")


def test_order_stale_before_state(w):                                 # L055, L032
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.release("libz", "1.0.0", 4), 409, "stale_time")                 # not already_released
    # S4 L540: a scan may lag up to 14 days, so day 4 passes the time check (unknown_release)
    err(w.scan("d1", 4, {"libz": "9.9.9"}), 409, "unknown_release")
    ok(w.advise("A1", day=5), 201)
    err(w.advise("A1", day=4), 409, "stale_time")                         # not already_exists
    ok(w.plan(7, 1), 201)
    err(w.plan(6, 1), 409, "stale_time")
    err(w.plan(7, 1), 409, "already_planned")


# --- §3 days ----------------------------------------------------------------------------

@pytest.mark.parametrize("day", [-1, 1.0, 1.5, True, False, "1", None, [1], {"d": 1}])
def test_day_must_be_non_negative_integer(w, day):                    # L030, L052
    for r in (
        w.feed.post("/releases", {"package": "libz", "version": "1.0.0", "day": day}),
        w.feed.post("/advisories", {"advisory_id": "A1", "package": "libz",
                                    "ranges": [{"introduced": None, "fixed": None}],
                                    "severity": 1, "likelihood": 1, "day": day}),
        w.scanner.post("/deployments/d1/scans", {"day": day, "packages": []}),
        w.ops.post("/deployments/d1/changes", {"day": day, "criticality": 2}),
        w.ops.post("/plans", {"day": day, "slots": 1}),
        w.ops.post("/tokens", {"team_id": "t1", "token": "x" + h.new_key(), "day": day}),
    ):
        err(r, 422, "validation_failed")


def test_missing_day(w):                                              # L030
    ok(w.advise("A1"), 201)
    err(w.feed.post("/releases", {"package": "libz", "version": "1.0.0"}), 422,
        "validation_failed")
    err(w.feed.post("/advisories/A1/exploited", {}), 422, "validation_failed")


def test_stale_time_changes_nothing_and_equal_day_ok(w):              # L032, L033
    ok(w.release("libz", "1.0.0", 3), 201)
    ok(w.release("libz", "1.1.0", 3), 201)                  # equal day accepted
    err(w.release("libz", "1.2.0", 2), 409, "stale_time")
    # 1.2.0 was not released by the stale request
    err(w.scan("d1", 3, {"libz": "1.2.0"}), 409, "unknown_release")
    ok(w.release("libz", "1.2.0", 3), 201)


def test_refusals_do_not_raise_day(w):                                # L033
    ok(w.release("libz", "1.0.0", 2), 201)
    err(w.release("libz", "1.0.0", 9), 409, "already_released")     # refused at day 9
    err(w.scan("d1", 9, {"libz": "7.7.7"}), 409, "unknown_release")
    err(w.release("LIBZ", "1.0.0", 9), 422, "validation_failed")
    ok(w.release("libz", "1.1.0", 3), 201)                          # 3 < 9 still fine
    assert w.summary()["day"] == 3


def test_day_rises_with_any_accepted_change(w):                       # L033, L162
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "fresh-1", "day": 4}), 200)
    assert w.summary()["day"] == 4
    ok(w.change("d1", 6, criticality=2), 200)
    assert w.summary()["day"] == 6
    err(w.release("libz", "1.0.0", 5), 409, "stale_time")


def test_large_day_values(w):                                         # L030, L011
    ok(w.release("libz", "1.0.0", 0), 201)
    ok(w.advise("A1", severity=95, day=1000000), 201)
    ok(w.scan("d3", 1000000, {"libz": "1.0.0"}), 200)
    ex = w.exposures()
    assert ex[0]["opened_day"] == 1000000 and ex[0]["fix_by"] == 1000007


# --- §3 versions, ranges, names --------------------------------------------------------

BAD_VERSIONS = ["01.0.0", "1.00.0", "1.0.00", "1.0", "1", "1.0.0.0", "v1.0.0", " 1.0.0",
                "1.0.0 ", "1.0.0\n", "1.0.0-rc1", "1.0.0+b", "1234567890.0.0",
                "0.1234567890.0", "+1.0.0", "-1.0.0", "1..0", "", "a.b.c",
                "١.0.0", "１.0.0", "1.0.0.", ".1.0.0", "1.-0.0", "1.0.0x"]


@pytest.mark.parametrize("version", BAD_VERSIONS + [1, 1.0, None, ["1.0.0"], True])
def test_bad_version_grammar_is_422(w, version):                      # L035, L037
    err(w.feed.post("/releases", {"package": "libz", "version": version, "day": 0}),
        422, "validation_failed")
    if version is not None:
        err(w.advise("A1", ranges=[{"introduced": version, "fixed": None}]),
            422, "validation_failed")
        err(w.advise("A1", ranges=[{"introduced": None, "fixed": version}]),
            422, "validation_failed")
    if isinstance(version, str):
        err(w.scan("d1", 0, {"libz": version}), 422, "validation_failed")


@pytest.mark.parametrize("version", ["0.0.0", "999999999.999999999.999999999",
                                     "10.20.30", "0.0.1", "100000000.0.0"])
def test_good_versions_accepted(w, version):                          # L035
    body = ok(w.release("libz", version), 201)
    assert body == {"release": {"ecosystem": "plain", "package": "libz", "version": version, "day": 0,
                                "requires": []}}  # S3: L407


def test_numeric_version_order(w):                                    # L036, L039
    w.ok_release("libz", "1.9.0", "1.10.0", "1.2.0", "999999999.0.0", "2.0.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.9.0", "fixed": "1.10.0"}]), 201)
    ok(w.advise("A2", ranges=[{"introduced": "1.10.0", "fixed": "999999999.0.0"}]), 201)
    ok(w.advise("A3", ranges=[{"introduced": None, "fixed": "1.9.0"}]), 201)
    ok(w.advise("A4", ranges=[{"introduced": "999999999.0.0", "fixed": None}]), 201)
    expected = {"1.9.0": {"A1"}, "1.10.0": {"A2"}, "1.2.0": {"A3"},
                "999999999.0.0": {"A4"}, "2.0.0": {"A2"}}
    for v, want in expected.items():
        ok(w.scan("d3", 0, {"libz": v}), 200)
        got = {e["advisory_id"] for e in w.exposures()}
        assert got == want, (v, got)


def test_range_bounds_inclusive_exclusive(w):                         # L039
    w.ok_release("libz", "1.0.0", "1.4.9", "1.5.0", "0.9.9")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.5.0"}]), 201)
    for v, exposed in (("0.9.9", False), ("1.0.0", True), ("1.4.9", True), ("1.5.0", False)):
        ok(w.scan("d3", 0, {"libz": v}), 200)
        assert bool(w.exposures()) is exposed, v


def test_range_null_null_and_multiple_ranges(w):                      # L038, L039, L002
    w.ok_release("libz", "1.0.0", "2.0.0", "3.0.0", "4.0.0")
    ok(w.advise("ALL", ranges=[{"introduced": None, "fixed": None}]), 201)
    ok(w.advise("TWO", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"},
                               {"introduced": "3.0.0", "fixed": "4.0.0"}]), 201)
    for v, want in (("1.0.0", {"ALL", "TWO"}), ("2.0.0", {"ALL"}),
                    ("3.0.0", {"ALL", "TWO"}), ("4.0.0", {"ALL"})):
        ok(w.scan("d3", 0, {"libz": v}), 200)
        assert {e["advisory_id"] for e in w.exposures()} == want, v


@pytest.mark.parametrize("rng", [
    {"introduced": "1.0.0", "fixed": "1.0.0"},             # equal
    {"introduced": "2.0.0", "fixed": "1.0.0"},             # inverted
    {"introduced": "1.10.0", "fixed": "1.9.0"},            # inverted numerically
    {"introduced": "1.0.0"},                               # missing key (D3)
    {"fixed": "1.0.0"},
    {},
    {"introduced": None, "fixed": None, "extra": 1},       # unnamed field (L053)
    ["1.0.0", "2.0.0"],
    "1.0.0",
    None,
])
def test_bad_ranges(w, rng):                                          # L038, L040, L053
    err(w.advise("A1", ranges=[rng]), 422, "validation_failed")


def test_range_count_limits(w):                                       # L101
    one = {"introduced": None, "fixed": "1.0.0"}
    err(w.advise("A0", ranges=[]), 422, "validation_failed")
    err(w.advise("A11", ranges=[one] * 11), 422, "validation_failed")
    err(w.advise("AX", ranges=one), 422, "validation_failed")
    ok(w.advise("A10", ranges=[one] * 10), 201)
    ok(w.advise("A1", ranges=[one]), 201)


BAD_PACKAGES = ["Libz", "-libz", "", "lib_z", "lib.z", "lib z", "a" * 65, "libz\n", "\nlibz",
                "lïbz", "LIBZ", 7, None]


@pytest.mark.parametrize("name", BAD_PACKAGES)
def test_bad_package_names(w, name):                                  # L041
    err(w.feed.post("/releases", {"package": name, "version": "1.0.0", "day": 0}),
        422, "validation_failed")
    err(w.advise("A1", package=name), 422, "validation_failed")


@pytest.mark.parametrize("name", ["a", "0", "a-", "0-a-b-", "a" * 64, "z9-9"])
def test_good_package_names(w, name):                                 # L041
    ok(w.release(name, "1.0.0"), 201)


BAD_IDS = ["", "a/b", "a b", "a" * 65, "a\n", "é", "a#b", "a?b", 5, None]


@pytest.mark.parametrize("ident", BAD_IDS)
def test_bad_advisory_ids(w, ident):                                  # L042
    err(w.advise(ident), 422, "validation_failed")


@pytest.mark.parametrize("ident", ["A", "a" * 64, "CVE-2026:1.x_Y", "...", "-", "0"])
def test_good_advisory_ids(w, ident):                                 # L042
    body = ok(w.advise(ident), 201)
    assert body["advisory"]["advisory_id"] == ident
    assert ok(w.ops.get(f"/advisories/{ident}"))["advisory"]["advisory_id"] == ident


# --- §4 body validation ----------------------------------------------------------------

def test_malformed_bodies(w):                                         # L052
    for content in ("", "not json", "{", "[]", "null", "1", '"x"', '{"day": 0,}'):
        err(w.feed.post("/releases", content=content), 422, "validation_failed")
        err(w.ops.post("/plans", content=content), 422, "validation_failed")


def test_unnamed_fields_rejected_everywhere(w):                       # L053
    ok(w.release("libz", "1.0.0"), 201)
    cases = [
        (w.feed, "/releases", {"package": "libz", "version": "1.1.0", "day": 0, "x": 1}),
        (w.feed, "/advisories", {"advisory_id": "A1", "package": "libz",
                                 "ranges": [{"introduced": None, "fixed": None}],
                                 "severity": 1, "likelihood": 1, "day": 0, "exploited_day": 1}),
        (w.feed, "/advisories/A1/exploited", {"day": 0, "why": "x"}),
        (w.scanner, "/deployments/d1/scans", {"day": 0, "packages": [], "source": "x"}),
        (w.scanner, "/deployments/d1/scans",
         {"day": 0, "packages": [{"package": "libz", "version": "1.0.0", "arch": "x"}]}),
        (w.ops, "/deployments/d1/changes", {"day": 0, "criticality": 2, "team_id": "t2"}),
        (w.ops, "/plans", {"day": 0, "slots": 1, "dry": True}),
        (w.ops, "/tokens", {"team_id": "t1", "token": "zz1", "day": 0, "x": 1}),
    ]
    ok(w.advise("A1"), 201)
    for caller, path, body in cases:
        err(caller.post(path, body), 422, "validation_failed")


def test_wrong_types(w):                                              # L052
    ok(w.release("libz", "1.0.0"), 201)
    err(w.advise("A1", severity=50.0), 422, "validation_failed")
    err(w.advise("A1", severity=True), 422, "validation_failed")
    err(w.advise("A1", severity="50"), 422, "validation_failed")
    err(w.advise("A1", likelihood=1.5), 422, "validation_failed")
    err(w.feed.post("/advisories", {"advisory_id": "A1", "package": "libz", "ranges": None,
                                    "severity": 1, "likelihood": 1, "day": 0}),
        422, "validation_failed")
    err(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": None}),
        422, "validation_failed")
    err(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": {"libz": "1.0.0"}}),
        422, "validation_failed")
    err(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": ["libz"]}),
        422, "validation_failed")
    err(w.scanner.post("/deployments/d1/scans", {"day": 0,
                                                 "packages": [{"package": "libz"}]}),
        422, "validation_failed")
    err(w.ops.post("/plans", {"day": 0, "slots": "1"}), 422, "validation_failed")
    err(w.ops.post("/plans", {"day": 0, "slots": 1.0}), 422, "validation_failed")
    err(w.ops.post("/plans", {"day": 0, "slots": False}), 422, "validation_failed")
    err(w.ops.post("/plans", {"day": 0}), 422, "validation_failed")
    # nothing above was accepted
    assert w.exposures() == []
    ok(w.advise("A1"), 201)


@pytest.mark.parametrize("sev,lik,good", [
    (0, 0, True), (100, 1000, True), (101, 0, False), (-1, 0, False),
    (0, 1001, False), (0, -1, False)])
def test_severity_likelihood_bounds(w, sev, lik, good):               # L102
    r = w.advise("A1", severity=sev, likelihood=lik)
    if good:
        ok(r, 201)
    else:
        err(r, 422, "validation_failed")


# --- §4 reset --------------------------------------------------------------------------

def _std(**over):
    import copy
    body = copy.deepcopy(h.STANDARD)
    body.update(over)
    return body


def _bad_resets():
    import copy
    s = h.STANDARD
    out = []
    for k in list(s):
        b = copy.deepcopy(s)
        del b[k]
        out.append(("missing " + k, b))
    out.append(("extra field", _std(extra=1)))
    b = copy.deepcopy(s); b["teams"][0]["extra"] = 1; out.append(("team extra", b))
    b = copy.deepcopy(s); b["deployments"][0]["x"] = 1; out.append(("dep extra", b))
    b = copy.deepcopy(s); b["teams"].append({"team_id": "t1", "token": "zz"})
    out.append(("dupe team", b))
    b = copy.deepcopy(s); b["deployments"].append(dict(b["deployments"][0]))
    out.append(("dupe dep", b))
    b = copy.deepcopy(s); b["feed_token"] = b["ops_token"]; out.append(("shared token", b))
    b = copy.deepcopy(s); b["teams"][1]["token"] = b["teams"][0]["token"]
    out.append(("team tokens shared", b))
    b = copy.deepcopy(s); b["scanner_token"] = h.T1; out.append(("scanner=team token", b))
    b = copy.deepcopy(s); b["feed_token"] = ""; out.append(("empty token", b))
    b = copy.deepcopy(s); b["teams"][0]["token"] = 5; out.append(("int token", b))
    for crit in (0, 6, 2.0, True, "3", None):
        b = copy.deepcopy(s); b["deployments"][0]["criticality"] = crit
        out.append((f"criticality {crit!r}", b))
    for win in ([], [7], [-1], [1, 1], [1.0], ["1"], None, 3, [True]):
        b = copy.deepcopy(s); b["deployments"][0]["windows"] = win
        out.append((f"windows {win!r}", b))
    b = copy.deepcopy(s); b["deployments"][0]["team_id"] = "t9"; out.append(("unknown team", b))
    b = copy.deepcopy(s); b["deployments"][0]["deployment_id"] = ""; out.append(("empty id", b))
    b = copy.deepcopy(s); b["deployments"][0]["deployment_id"] = "a/b"; out.append(("bad id", b))
    b = copy.deepcopy(s); b["teams"][0]["team_id"] = "t 1"; out.append(("bad team id", b))
    b = copy.deepcopy(s); b["teams"] = {}; out.append(("teams not list", b))
    out.append(("array body", [s]))
    return out


@pytest.mark.parametrize("label,body", _bad_resets(), ids=[x[0] for x in _bad_resets()])
def test_invalid_reset_is_422_and_changes_nothing(w, label, body):    # L057–L062
    ok(w.release("libz", "1.0.0", 4), 201)
    r = h.reset(body)
    err(r, 422, "validation_failed")
    # old state intact: old tokens work, the release exists, the day is still 4
    err(w.release("libz", "1.0.0", 4), 409, "already_released")
    assert w.summary()["day"] == 4
    assert w.deployment("d1", w.t1)["criticality"] == 3


def test_reset_non_json(w):                                           # L057
    import httpx
    r = httpx.post(f"{h.BASE_URL}/_test/reset", content="{nope",
                   headers={"Content-Type": "application/json"}, timeout=10)
    err(r, 422, "validation_failed")


def test_reset_replaces_everything(w):                                # L056, L063
    ok(w.release("libz", "1.0.0", 0), 201)
    ok(w.advise("A1", day=0), 201)
    ok(w.scan("d1", 3, {"libz": "1.0.0"}), 200)
    ok(w.plan(9, 1), 201)
    k = h.new_key()
    ok(w.release("libz", "1.1.0", 9, key=k), 201)
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed2", "day": 9}), 200)
    body = _std(deployments=[{"deployment_id": "d1", "team_id": "t2", "criticality": 4,
                              "windows": [6]}])
    ok(h.reset(body), 204)
    # rotated token is gone, original feed token works again
    err(w.client("feed2").post("/releases", {"package": "libz", "version": "1.0.0",
                                             "day": 0}), 401, "unauthenticated")
    ok(w.release("libz", "1.0.0", 0), 201)            # no releases survived; day back to 0
    err(w.ops.get("/advisories/A1"), 404, "not_found")
    err(w.ops.get("/deployments/d2"), 404, "not_found")
    d = w.deployment("d1")
    assert d == {"deployment_id": "d1", "team_id": "t2", "criticality": 4, "windows": [6],
                 "packages": [], "last_scan_day": None}
    assert w.exposures() == []
    assert w.summary() == {"day": 0, "open_exposures": 0, "overdue": 0,
                           "exploited_open": 0, "risk": 0}
    ok(w.plan(9, 1), 201)                              # no plan survived
    # key spaces were reset: the old key with another body is new again
    ok(w.release("libz", "1.1.0", 9, key=k), 201)
    # token taken history is reset: feed2 can be given again
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed2", "day": 9}), 200)


def test_reset_empty_fleet(w):                                        # L056
    ok(h.reset({"teams": [], "deployments": [], "feed_token": "f", "scanner_token": "s",
                "ops_token": "o"}), 204)
    o = h.Api("o")
    try:
        assert ok(o.get("/summary"))["open_exposures"] == 0
        assert ok(o.get("/exposures")) == {"exposures": [], "has_more": False}
    finally:
        o.close()


# --- §5 tokens (D1) --------------------------------------------------------------------

def test_team_token_rotation(w):                                      # L078, L082, L083
    r = ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-new", "day": 2}), 200)
    assert r == {"token": {"team_id": "t1", "day": 2}}
    err(w.t1.get("/deployments/d1"), 401, "unauthenticated")
    new = w.client("t1-new")
    assert w.deployment("d1", new)["team_id"] == "t1"
    err(new.get("/deployments/d2"), 404, "not_found")
    err(new.get("/summary"), 403, "forbidden")


def test_token_answer_never_repeats_token(w):                         # L083
    for body in ({"team_id": "t2", "token": "SECRET-team-x", "day": 0},
                 {"role": "feed", "token": "SECRET-feed-x", "day": 0},
                 {"role": "scanner", "token": "SECRET-scan-x", "day": 0}):
        r = w.ops.post("/tokens", body)
        ok(r, 200)
        assert body["token"] not in r.text


def test_feed_and_scanner_rotation(w):                                # L078, L082
    r = ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-2", "day": 1}), 200)
    assert r == {"token": {"role": "feed", "day": 1}}
    err(w.release("libz", "1.0.0", 1), 401, "unauthenticated")
    feed2 = w.client("feed-2")
    ok(feed2.post("/releases", {"package": "libz", "version": "1.0.0", "day": 1}), 201)
    r = ok(w.ops.post("/tokens", {"role": "scanner", "token": "scan-2", "day": 1}), 200)
    assert r == {"token": {"role": "scanner", "day": 1}}
    err(w.scan("d1", 1, {}), 401, "unauthenticated")
    scan2 = w.client("scan-2")
    ok(scan2.post("/deployments/d1/scans", {"day": 1, "packages": []}), 200)
    err(scan2.post("/releases", {"package": "libz", "version": "1.1.0", "day": 1}),
        403, "forbidden")


@pytest.mark.parametrize("body", [
    {"role": "feed", "team_id": "t1", "token": "n1", "day": 0},     # both
    {"token": "n1", "day": 0},                                      # neither
    {"role": "ops", "token": "n1", "day": 0},
    {"role": "team", "token": "n1", "day": 0},
    {"role": "Feed", "token": "n1", "day": 0},
    {"role": None, "token": "n1", "day": 0},
    {"feed": True, "token": "n1", "day": 0},
    {"scanner": "x", "token": "n1", "day": 0},
    {"team_id": "t1", "day": 0},                                    # no token
    {"team_id": "t1", "token": "", "day": 0},
    {"team_id": "t1", "token": 5, "day": 0},
    {"team_id": "t1", "token": None, "day": 0},
    {"team_id": 1, "token": "n1", "day": 0},
    {"team_id": "t1", "token": "n1"},
])
def test_token_body_validation(w, body):                              # L079 (D1)
    err(w.ops.post("/tokens", body), 422, "validation_failed")
    ok(w.t1.get("/deployments/d1"))                                 # nothing rotated


def test_token_unknown_team_404(w):                                   # L080
    err(w.ops.post("/tokens", {"team_id": "t9", "token": "n1", "day": 0}), 404, "not_found")


@pytest.mark.parametrize("taken", [h.OPS, h.FEED, h.SCANNER, h.T1, h.T2])
def test_token_taken_for_held_tokens(w, taken):                       # L081
    err(w.ops.post("/tokens", {"team_id": "t1", "token": taken, "day": 0}), 409, "token_taken")
    err(w.ops.post("/tokens", {"role": "feed", "token": taken, "day": 0}), 409, "token_taken")
    ok(w.t1.get("/deployments/d1"))


def test_token_taken_for_old_tokens(w):                               # L081
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-b", "day": 0}), 200)
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-c", "day": 0}), 200)
    for t in (h.T1, "t1-b", "t1-c"):
        err(w.ops.post("/tokens", {"team_id": "t2", "token": t, "day": 0}), 409, "token_taken")
        err(w.ops.post("/tokens", {"team_id": "t1", "token": t, "day": 0}), 409, "token_taken")
        err(w.ops.post("/tokens", {"role": "scanner", "token": t, "day": 0}), 409,
            "token_taken")
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-b", "day": 0}), 200)
    err(w.ops.post("/tokens", {"role": "feed", "token": h.FEED, "day": 0}), 409, "token_taken")
    err(w.ops.post("/tokens", {"team_id": "t2", "token": h.FEED, "day": 0}), 409, "token_taken")


def test_token_stale(w):                                              # L032
    ok(w.release("libz", "1.0.0", 5), 201)
    err(w.ops.post("/tokens", {"team_id": "t1", "token": "n1", "day": 4}), 409, "stale_time")
    ok(w.t1.get("/deployments/d1"))

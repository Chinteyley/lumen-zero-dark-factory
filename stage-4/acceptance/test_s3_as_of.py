"""Stage 3 reading the past: `as_of` on GET /exposures, /summary and /deployments/{id}
(L430-L444, D33, D35), checked against the stage-3 model's end-of-day history."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok, req
from model3 import Model3

TEAMS = {"t1": h.T1, "t2": h.T2}
DEPS = ("d1", "d10", "d2", "d3")


class Both:
    def __init__(self, w):
        self.w = w
        self.m = Model3(h.STANDARD)

    def rel(self, pkg, v, requires=(), eco="plain", day=0):
        ok(self.w.release(pkg, v, day, eco=eco, requires=list(requires)), 201)
        self.m.release((eco, pkg), v, day, list(requires))

    def adv(self, adv_id, pkg, fixed, severity, eco="plain", day=0):
        ranges = [{"introduced": None, "fixed": fixed}]
        ok(self.w.advise(adv_id, package=pkg, ranges=ranges, severity=severity, eco=eco,
                         day=day), 201)
        self.m.advise(adv_id, (eco, pkg), ranges, severity, day)

    def scan(self, dep, running, day):
        run = {(p if isinstance(p, tuple) else ("plain", p)): v for p, v in running.items()}
        ok(self.w.scan(dep, day, run))
        self.m.scan(dep, run, day)

    def flag(self, adv_id, day):
        ok(self.w.flag(adv_id, day))
        self.m.flag(adv_id, day)

    def change(self, dep, day, **kw):
        ok(self.w.change(dep, day, **kw))
        self.m.change(dep, day, **kw)

    def plan(self, day, slots):
        ok(self.w.plan(day, slots), 201)
        self.m.accept(day)


def story(w):
    """Exposures that open, change version and via, get flagged, go overdue and close, with
    criticality and window changes, over days 0-12 with gaps."""
    b = Both(w)
    for v in ("1.0.0", "1.5.0", "2.0.0"):
        b.rel("libz", v)
    b.rel("api", "1.0.0", [req("libz")])
    b.rel("api", "2.0.0")
    b.rel("libz", "1.0", eco="heron")
    b.adv("A1", "libz", "2.0.0", 95, day=1)                    # fix_by opened + 7
    b.scan("d3", {"api": "1.0.0", "libz": "1.0.0"}, 1)        # d3/A1 opens day 1, fix_by 8
    b.scan("d1", {"libz": "1.0.0", ("heron", "libz"): "1"}, 2)    # d1/A1 opens 2, fix_by 9
    b.adv("H1", "libz", "2.0", 50, eco="heron", day=2)          # d1/H1 opens 2, fix_by 92
    b.scan("d3", {"api": "2.0.0", "libz": "1.5.0"}, 3)        # same exposure, 1.5.0, via libz
    b.flag("A1", 4)
    b.change("d3", 4, criticality=4, windows=[2, 5])
    b.adv("A2", "api", "3.0.0", 30, day=6)                      # d3/A2 opens 6
    b.plan(7, 3)                                                # a plan changes no reads
    b.scan("d1", {("heron", "libz"): "1.0.0"}, 10)            # d1/A1 closes on day 10
    b.change("d1", 10, criticality=5)
    b.scan("d2", {"libz": "1.0.0"}, 12)                       # d2 first scan on 12
    return b


def compare_day(w, m, d):
    v = m.at(d)
    assert w.exposures(as_of=d) == v.exposures(), f"L434 exposures as_of {d}"
    assert w.summary(as_of=d) == v.summary(), f"L437 summary as_of {d}"
    for t, tok in TEAMS.items():
        c = w.client(tok)
        assert w.exposures(c, as_of=d) == v.exposures(team=t), f"L438 team {t} as_of {d}"
    for eco in ("plain", "heron"):
        assert w.exposures(as_of=d, ecosystem=eco) == v.exposures(ecosystem=eco)
    for dep in DEPS:
        assert w.deployment(dep, as_of=d) == v.deployment(dep), f"L440 {dep} as_of {d}"


def compare_all(w, m):
    for d in range(m.day + 1):
        compare_day(w, m, d)


# --- semantics ------------------------------------------------------------------------------

def test_every_day_matches_model(w):                                    # L433-L441, D35
    b = story(w)
    compare_all(w, b.m)


def test_story_explicit_points(w):                                       # L434-L441
    story(w)
    assert w.exposures(as_of=0) == []
    assert w.summary(as_of=0) == {"day": 0, "open_exposures": 0, "overdue": 0,
                                  "exploited_open": 0, "risk": 0}
    d3 = w.deployment("d3", as_of=0)
    assert d3 == {"deployment_id": "d3", "team_id": "t1", "criticality": 1,
                  "windows": [0, 1, 2, 3, 4, 5, 6], "packages": [], "last_scan_day": None}
    e = w.exposures(as_of=1)
    assert [(x["deployment_id"], x["advisory_id"], x["version"], x["via"], x["opened_day"],
             x["fix_by"], x["exploited"], x["overdue"]) for x in e] == \
        [("d3", "A1", "1.0.0", ["api"], 1, 8, False, False)]
    e = {(x["deployment_id"], x["advisory_id"]): x for x in w.exposures(as_of=3)}
    assert (e[("d3", "A1")]["version"], e[("d3", "A1")]["via"]) == ("1.5.0", ["libz"])
    assert e[("d1", "H1")]["version"] == "1" and e[("d1", "H1")]["via"] == ["libz"]
    assert not any(x["exploited"] for x in e.values())
    assert all(x["exploited"] for x in w.exposures(as_of=4) if x["advisory_id"] == "A1")
    assert ("d3", "A2") not in {(x["deployment_id"], x["advisory_id"])
                                for x in w.exposures(as_of=5)}
    e = {(x["deployment_id"], x["advisory_id"]): x for x in w.exposures(as_of=8)}
    assert e[("d3", "A1")]["overdue"] is False                 # 8 > 8 is false
    e = {(x["deployment_id"], x["advisory_id"]): x for x in w.exposures(as_of=9)}
    assert e[("d3", "A1")]["overdue"] is True and e[("d1", "A1")]["overdue"] is False
    s = w.summary(as_of=9)
    # d3 crit 4 (from day 4): A1 95*10*5, A2 30; d1 crit 3: A1 95*10, H1 50
    assert s == {"day": 9, "open_exposures": 4, "overdue": 1, "exploited_open": 2,
                 "risk": 4 * 95 * 10 * 5 + 4 * 30 + 3 * 95 * 10 + 3 * 50}
    assert ("d1", "A1") not in {(x["deployment_id"], x["advisory_id"])
                                for x in w.exposures(as_of=10)}
    assert w.deployment("d1", as_of=9)["criticality"] == 3
    assert w.deployment("d1", as_of=10)["criticality"] == 5
    assert w.deployment("d3", as_of=3)["windows"] == [0, 1, 2, 3, 4, 5, 6]
    assert w.deployment("d3", as_of=4)["windows"] == [2, 5]
    assert w.deployment("d3", as_of=2)["packages"] == [
        {"ecosystem": "plain", "package": "api", "version": "1.0.0"},
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    assert w.deployment("d3", as_of=2)["last_scan_day"] == 1
    assert w.deployment("d2", as_of=11)["last_scan_day"] is None
    assert w.deployment("d2", as_of=11)["packages"] == []
    assert w.deployment("d2", as_of=12)["last_scan_day"] == 12
    assert w.deployment("d1", as_of=9)["packages"] == [
        {"ecosystem": "heron", "package": "libz", "version": "1"},
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]


def test_highest_day_equals_current(w):                                  # L443, L442
    story(w)
    assert w.exposures(as_of=12) == w.exposures()
    assert w.summary(as_of=12) == w.summary()
    for dep in DEPS:
        assert w.deployment(dep, as_of=12) == w.deployment(dep)


def test_gap_day_uses_last_state_with_its_own_day(w):                   # L433, L436, L437
    b = Both(w)
    b.rel("libz", "1.0.0")
    b.adv("A1", "libz", "2.0.0", 95, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 1)                      # fix_by 8
    b.rel("x", "1.0.0", day=20)
    for d in (8, 9, 19):
        s = w.summary(as_of=d)
        assert s["day"] == d and s["overdue"] == (1 if d > 8 else 0)
        assert s["risk"] == 95 * (5 if d > 8 else 1)
        assert w.exposures(as_of=d)[0]["overdue"] is (d > 8)
    compare_all(w, b.m)


def test_same_day_requests_all_count(w):                                 # L433, D35, D8
    b = Both(w)
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0")
    b.adv("A1", "libz", "2.0.0", 50, day=1)
    b.scan("d3", {"libz": "1.0.0"}, 2)
    b.scan("d1", {"libz": "1.0.0"}, 3)
    b.scan("d3", {"libz": "2.0.0"}, 3)                      # same day: d3 closes on 3
    b.flag("A1", 3)
    b.change("d1", 3, criticality=1)
    assert [x["deployment_id"] for x in w.exposures(as_of=2)] == ["d3"]
    assert [x["deployment_id"] for x in w.exposures(as_of=3)] == ["d1"]
    assert w.exposures(as_of=2)[0]["exploited"] is False
    assert w.summary(as_of=2)["risk"] == 50
    assert w.summary(as_of=3)["risk"] == 1 * 50 * 10
    compare_all(w, b.m)


def test_flag_on_as_of_day_counts(w):                                    # L435
    b = Both(w)
    b.rel("libz", "1.0.0")
    b.adv("A1", "libz", "2.0.0", 50, day=0)
    b.scan("d3", {"libz": "1.0.0"}, 0)
    b.flag("A1", 5)
    assert w.exposures(as_of=4)[0]["exploited"] is False
    assert w.exposures(as_of=5)[0]["exploited"] is True
    assert w.summary(as_of=4)["exploited_open"] == 0
    assert w.summary(as_of=5)["exploited_open"] == 1


def test_criticality_on_the_day(w):                                     # L437, L161
    b = Both(w)
    b.rel("libz", "1.0.0")
    b.adv("A1", "libz", "2.0.0", 10, day=0)
    b.scan("d3", {"libz": "1.0.0"}, 0)
    b.change("d3", 3, criticality=5)
    b.change("d3", 6, criticality=2)
    assert [w.summary(as_of=d)["risk"] for d in range(7)] == [10, 10, 10, 50, 50, 50, 20]


def test_closed_and_reopened_is_new_exposure_in_past(w):                 # L434, L132
    b = Both(w)
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0")
    b.adv("A1", "libz", "2.0.0", 95, day=0)
    b.scan("d3", {"libz": "1.0.0"}, 1)
    b.scan("d3", {"libz": "2.0.0"}, 3)
    b.scan("d3", {"libz": "1.0.0"}, 5)
    got = [[(x["opened_day"], x["fix_by"]) for x in w.exposures(as_of=d)] for d in range(6)]
    assert got == [[], [(1, 8)], [(1, 8)], [], [], [(5, 12)]]       # highest day is 5


def test_paging_filters_and_teams_apply_with_as_of(w):                   # L438
    b = story(w)
    v = b.m.at(9)
    want = v.exposures()
    page = ok(w.ops.get("/exposures", params={"as_of": 9, "limit": 2}))
    assert page["exposures"] == want[:2] and page["has_more"] is True
    after = f"{want[1]['deployment_id']}/{want[1]['advisory_id']}"
    page = ok(w.ops.get("/exposures", params={"as_of": 9, "limit": 2, "after": after}))
    assert page["exposures"] == want[2:4] and page["has_more"] is (len(want) > 4)
    page = ok(w.ops.get("/exposures", params={"as_of": 9, "deployment_id": "d3"}))
    assert page["exposures"] == [x for x in want if x["deployment_id"] == "d3"]
    page = ok(w.t1.get("/exposures", params={"as_of": 9, "deployment_id": "d1"}))
    assert page["exposures"] == [x for x in want if x["deployment_id"] == "d1"]
    err(w.t2.get("/exposures", params={"as_of": 9, "deployment_id": "d1"}), 404, "not_found")
    page = ok(w.ops.get("/exposures", params={"as_of": 9, "ecosystem": "heron"}))
    assert page["exposures"] == [x for x in want if x["ecosystem"] == "heron"]
    assert w.deployment("d3", caller=w.t1, as_of=2) == b.m.at(2).deployment("d3")
    err(w.t2.get("/deployments/d3", params={"as_of": 2}), 404, "not_found")


def test_rotated_token_reads_the_past(w):                                # L082, L438
    b = story(w)
    ok(w.ops.post("/tokens", {"team_id": "t1", "token": "t1-new", "day": 12}))
    c = w.client("t1-new")
    assert w.exposures(c, as_of=3) == b.m.at(3).exposures(team="t1")
    err(w.t1.get("/exposures", params={"as_of": 3}), 401, "unauthenticated")


def test_reset_clears_history(w):                                        # L063, L430
    story(w)
    ok(h.reset(h.STANDARD), 204)
    assert w.exposures(as_of=0) == []
    assert w.deployment("d3", as_of=0)["packages"] == []
    for path in ("/exposures", "/summary", "/deployments/d3"):
        err(w.ops.get(path, params={"as_of": 1}), 422, "validation_failed")


@pytest.mark.restart
def test_history_survives_restart(w, needs_restart):                    # L444, L029
    b = story(w)
    h.restart_service()
    compare_all(w, b.m)
    err(w.ops.get("/summary", params={"as_of": 13}), 422, "validation_failed")


# --- validation and order (L430-L432, L439, D33) -------------------------------------------

BAD = ["-1", "+1", "", " 1", "1 ", "1.0", "1e1", "a", "0x1", "١", "１", "true",
       "99999999999999999999999", "13", "100"]
PATHS = ["/exposures", "/summary", "/deployments/d3"]


@pytest.fixture
def storied(w):
    return story(w)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("value", BAD)
def test_bad_as_of_422(w, storied, path, value):                         # L431, L439, D33
    err(w.ops.get(path, params={"as_of": value}), 422, "validation_failed")


@pytest.mark.parametrize("path", PATHS)
def test_repeated_as_of_422(w, storied, path):                           # L431, D33
    err(w.ops.get(path, params=[("as_of", "3"), ("as_of", "3")]), 422, "validation_failed")


@pytest.mark.parametrize("path", PATHS)
def test_as_of_zero_and_highest_ok(w, storied, path):                    # L430, L439
    ok(w.ops.get(path, params={"as_of": "0"}))
    ok(w.ops.get(path, params={"as_of": "12"}))


@pytest.mark.parametrize("path", PATHS)
def test_leading_zeros_as_of(w, storied, path):                          # D39, D14
    for padded, plain in (("009", "9"), ("00", "0"), ("012", "12")):
        assert ok(w.ops.get(path, params={"as_of": padded})) == \
            ok(w.ops.get(path, params={"as_of": plain})), padded
    err(w.ops.get(path, params={"as_of": "013"}), 422, "validation_failed")


def test_refused_higher_day_does_not_raise_limit(w, storied):            # L430, L033
    err(w.release("libz", "1.0.0", 15), 409, "already_released")
    err(w.ops.get("/summary", params={"as_of": 13}), 422, "validation_failed")
    err(w.ops.get("/summary", params={"as_of": 15}), 422, "validation_failed")
    ok(w.ops.get("/summary", params={"as_of": 12}))


def test_fresh_reset_only_day_zero(w):                                  # L430, L063
    assert w.summary(as_of=0)["day"] == 0
    err(w.ops.get("/summary", params={"as_of": 1}), 422, "validation_failed")


@pytest.mark.parametrize("path", ["/summary", "/deployments/d3"])
def test_unknown_parameter_422(w, storied, path):                        # D33, D5
    err(w.ops.get(path, params={"asof": 3}), 422, "validation_failed")
    err(w.ops.get(path, params={"as_of": 3, "x": 1}), 422, "validation_failed")


def test_exposures_order_404_before_as_of(w, storied):                   # L432, D33, D19
    err(w.ops.get("/exposures", params={"deployment_id": "nope", "as_of": "x"}), 404,
        "not_found")
    err(w.t2.get("/exposures", params={"deployment_id": "d3", "as_of": "99"}), 404,
        "not_found")
    err(w.ops.get("/exposures", params={"deployment_id": "nope", "limit": "0",
                                        "as_of": "x"}), 404, "not_found")


def test_exposures_bad_limit_after_ecosystem_with_good_as_of(w, storied):  # L432
    for params in ({"limit": "0"}, {"limit": "501"}, {"after": "x"}, {"ecosystem": "nope"}):
        err(w.ops.get("/exposures", params={**params, "as_of": 3}), 422, "validation_failed")
        err(w.ops.get("/exposures", params={**params, "as_of": "x"}), 422, "validation_failed")


@pytest.mark.parametrize("path", PATHS)
def test_token_and_permission_before_as_of(w, storied, path):            # L055, L439
    err(w.anon.get(path, params={"as_of": "x"}), 401, "unauthenticated")
    err(w.feed.get(path, params={"as_of": "x"}), 403, "forbidden")
    err(w.scanner.get(path, params={"as_of": "99"}), 403, "forbidden")


def test_summary_team_forbidden_before_as_of(w, storied):                # L076, L055
    err(w.t1.get("/summary", params={"as_of": "x"}), 403, "forbidden")


def test_deployment_path_404_before_as_of(w, storied):                   # L439, D33
    err(w.ops.get("/deployments/nope", params={"as_of": "x"}), 404, "not_found")
    err(w.t2.get("/deployments/d1", params={"as_of": "99"}), 404, "not_found")
    err(w.t2.get("/deployments/d1", params={"as_of": "3"}), 404, "not_found")

"""Stage 3 `via`: the top-level packages that bring an exposure's package in (L408-L416,
D31, D32)."""
from __future__ import annotations

from helpers import ok, req

ALL = {"introduced": None, "fixed": None}


def rel(w, package, version, requires=(), eco=None, day=0):
    ok(w.release(package, version, day, eco=eco, requires=list(requires)), 201)


def adv(w, advisory_id, package, eco=None, day=0, introduced=None, fixed="9.0.0"):
    ok(w.advise(advisory_id, package=package, eco=eco, day=day,
                ranges=[{"introduced": introduced, "fixed": fixed}]), 201)


def vias(w, caller=None, **params):
    return {(e["deployment_id"], e["advisory_id"]): e["via"]
            for e in w.exposures(caller, **params)}


def test_no_requirements_package_is_its_own_top(w):                     # L411, L413
    rel(w, "libz", "1.0.0")
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    ex = w.exposures()
    assert len(ex) == 1 and ex[0]["via"] == ["libz"]


def test_chain_is_transitive(w):                                        # L412
    rel(w, "libz", "1.0.0")
    rel(w, "mid", "1.0.0", [req("libz")])
    rel(w, "app", "1.0.0", [req("mid")])
    for a, p in (("A1", "libz"), ("A2", "mid"), ("A3", "app")):
        adv(w, a, p)
    ok(w.scan("d3", 0, {"app": "1.0.0", "mid": "1.0.0", "libz": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["app"], ("d3", "A2"): ["app"], ("d3", "A3"): ["app"]}


def test_diamond_names_each_top_once_in_string_order(w):                 # L412, L414
    rel(w, "libz", "1.0.0")
    rel(w, "mid-a", "1.0.0", [req("libz")])
    rel(w, "mid-b", "1.0.0", [req("libz")])
    rel(w, "a2", "1.0.0", [req("mid-a"), req("mid-b")])
    rel(w, "a10", "1.0.0", [req("libz")])
    rel(w, "b", "1.0.0", [req("mid-b")])
    adv(w, "A1", "libz")
    adv(w, "A2", "mid-b")
    ok(w.scan("d3", 0, {"libz": "1.0.0", "mid-a": "1.0.0", "mid-b": "1.0.0", "a2": "1.0.0",
                        "a10": "1.0.0", "b": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["a10", "a2", "b"], ("d3", "A2"): ["a2", "b"]}


def test_edges_only_between_packages_run(w):                            # L412
    rel(w, "libz", "1.0.0")
    rel(w, "mid", "1.0.0", [req("libz")])
    rel(w, "app", "1.0.0", [req("mid")])
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {"app": "1.0.0", "libz": "1.0.0"}))        # mid not run
    assert vias(w) == {("d3", "A1"): ["libz"]}


def test_requirement_that_does_not_hold_still_links(w):                  # L410, D32
    rel(w, "libz", "1.0.0")
    rel(w, "api", "1.0.0", [req("libz", "5.0.0", None)])
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {"api": "1.0.0", "libz": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["api"]}


def test_cycle_without_top_is_empty(w):                                  # L415
    rel(w, "a", "1.0.0", [req("b")])
    rel(w, "b", "1.0.0", [req("a")])
    adv(w, "A1", "a")
    adv(w, "A2", "b")
    ok(w.scan("d3", 0, {"a": "1.0.0", "b": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): [], ("d3", "A2"): []}


def test_self_cycle_impossible_but_cycle_below_top(w):                    # L412, L415
    rel(w, "a", "1.0.0", [req("b")])
    rel(w, "b", "1.0.0", [req("c")])
    rel(w, "c", "1.0.0", [req("a")])
    rel(w, "top", "1.0.0", [req("b")])
    rel(w, "lone", "1.0.0")
    for a, p in (("A1", "a"), ("A2", "b"), ("A3", "c"), ("A4", "top"), ("A5", "lone")):
        adv(w, a, p)
    ok(w.scan("d3", 0, {"a": "1.0.0", "b": "1.0.0", "c": "1.0.0", "top": "1.0.0",
                        "lone": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["top"], ("d3", "A2"): ["top"], ("d3", "A3"): ["top"],
                       ("d3", "A4"): ["top"], ("d3", "A5"): ["lone"]}


def test_requirement_of_other_version_does_not_count(w):                 # L408
    rel(w, "libz", "1.0.0")
    rel(w, "api", "1.0.0")
    rel(w, "api", "2.0.0", [req("libz")])
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {"api": "1.0.0", "libz": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["libz"]}


def test_rescan_recomputes_via_exposure_continues(w):                    # L416, D4
    rel(w, "libz", "1.0.0")
    rel(w, "libz", "1.1.0")
    rel(w, "api", "1.0.0", [req("libz")])
    rel(w, "api", "2.0.0")
    adv(w, "A1", "libz")
    ok(w.scan("d3", 1, {"api": "1.0.0", "libz": "1.0.0"}))
    e = w.exposures()[0]
    assert (e["via"], e["opened_day"]) == (["api"], 1)
    ok(w.scan("d3", 2, {"api": "2.0.0", "libz": "1.1.0"}))
    e = w.exposures()[0]
    assert (e["via"], e["opened_day"], e["version"]) == (["libz"], 1, "1.1.0")
    ok(w.scan("d3", 3, {"api": "1.0.0", "libz": "1.1.0"}))
    assert w.exposures()[0]["via"] == ["api"]


def test_same_version_other_spelling_uses_release_requirements(w):      # L408, D31
    rel(w, "libz", "1.0", eco="heron")
    rel(w, "api", "1.0", [req("libz")], eco="heron")
    adv(w, "A1", "libz", eco="heron", fixed="9.0")
    ok(w.scan("d3", 0, {("heron", "api"): "0!1.0.0", ("heron", "libz"): "1"}))
    e = w.exposures()[0]
    assert (e["via"], e["version"]) == (["api"], "1")


def test_yanked_release_requirements_still_count(w):                    # L408, D31
    rel(w, "libz", "1.0.0")
    rel(w, "api", "1.0.0", [req("libz")])
    ok(w.yank("api", "1.0.0", 0))
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {"api": "1.0.0", "libz": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["api"]}


def test_requirements_stay_in_the_ecosystem_names_only(w):               # L401, L414, D32
    rel(w, "libz", "1.0.0", eco="wren")
    rel(w, "libz", "1.0", eco="crane")
    rel(w, "api", "1.0.0", [req("libz")], eco="wren")
    adv(w, "W1", "libz", eco="wren")
    adv(w, "C1", "libz", eco="crane", fixed="9.0")
    ok(w.scan("d3", 0, {("wren", "api"): "1.0.0", ("wren", "libz"): "1.0.0",
                        ("crane", "libz"): "1.0"}))
    rows = {e["advisory_id"]: e for e in w.exposures()}
    assert rows["W1"]["via"] == ["api"] and rows["W1"]["ecosystem"] == "wren"
    assert rows["C1"]["via"] == ["libz"] and rows["C1"]["ecosystem"] == "crane"


def test_crane_requirement_to_plain_name_does_not_cross(w):             # L401
    rel(w, "libz", "1.0.0")                                       # plain libz
    rel(w, "app", "1.0", [req("libz")], eco="crane")            # names crane libz
    adv(w, "A1", "libz")
    ok(w.scan("d3", 0, {("crane", "app"): "1.0", "libz": "1.0.0"}))
    assert vias(w) == {("d3", "A1"): ["libz"]}


def test_every_caller_and_filter_sees_via(w):                           # L411, L438
    rel(w, "libz", "1.0.0", eco="wren")
    rel(w, "api", "1.0.0", [req("libz")], eco="wren")
    adv(w, "A1", "libz", eco="wren")
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {("wren", "api"): "1.0.0", ("wren", "libz"): "1.0.0"}))
    assert set(map(tuple, vias(w).values())) == {("api",)}
    assert list(vias(w, w.t1).values()) == [["api"], ["api"]]
    assert list(vias(w, w.t2, deployment_id="d2").values()) == [["api"]]
    assert list(vias(w, ecosystem="wren").values()) == [["api"]] * 4
    page = ok(w.ops.get("/exposures", params={"limit": 1}))
    assert page["exposures"][0]["via"] == ["api"] and page["has_more"] is True


def test_exposure_record_fields(w):                                     # L411, L134, L205
    rel(w, "libz", "1.0.0")
    adv(w, "A1", "libz")
    ok(w.scan("d3", 2, {"libz": "1.0.0"}))
    assert w.exposures() == [{
        "deployment_id": "d3", "advisory_id": "A1", "ecosystem": "plain", "package": "libz",
        "version": "1.0.0", "opened_day": 2, "fix_by": 92, "exploited": False,
        "overdue": False, "via": ["libz"], "accepted_until": None}]  # S4: L566
    assert w.exposures(w.t1) == w.exposures()

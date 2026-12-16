"""Stage 2 ecosystems: the field, packages keyed by ecosystem and name, records carrying
`ecosystem`, package order and the `ecosystem` filter of GET /exposures (L200-L208,
D17-D19)."""
from __future__ import annotations

import pytest

from helpers import err, ok

BAD_ECOSYSTEMS = [None, "", "Plain", "WREN", "npm", " plain", "plain ", 1, True, ["plain"],
                  {"e": "plain"}]


def test_ecosystem_values_validated_everywhere(w):                 # L203, D17
    ok(w.release("libz", "1.0.0"), 201)
    for bad in BAD_ECOSYSTEMS:
        err(w.feed.post("/releases", {"ecosystem": bad, "package": "libz", "version": "1.0.1",
                                      "day": 0}), 422, "validation_failed")
        err(w.feed.post("/advisories", {
            "advisory_id": "A1", "ecosystem": bad, "package": "libz",
            "ranges": [{"introduced": None, "fixed": None}], "severity": 50, "likelihood": 1,
            "day": 0}), 422, "validation_failed")
        err(w.scanner.post("/deployments/d1/scans", {"day": 0, "packages": [
            {"ecosystem": bad, "package": "libz", "version": "1.0.0"}]}), 422,
            "validation_failed")
        err(w.feed.post("/yanks", {"ecosystem": bad, "package": "libz", "version": "1.0.0",
                                   "day": 0}), 422, "validation_failed")
    assert w.deployment("d1")["packages"] == []
    err(w.ops.get("/advisories/A1"), 404, "not_found")


def test_absent_ecosystem_means_plain(w):                            # L202
    assert ok(w.release("libz", "1.0.0"), 201)["release"]["ecosystem"] == "plain"
    err(w.release("libz", "1.0.0", eco="plain"), 409, "already_released")
    ok(w.release("libz", "1.1.0", eco="plain"), 201)
    err(w.release("libz", "1.1.0"), 409, "already_released")
    ok(w.scan("d1", 0, {("plain", "libz"): "1.1.0"}))
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}]), 201)
    ex = w.exposures()
    assert [(e["ecosystem"], e["package"]) for e in ex] == [("plain", "libz")]


def test_records_carry_ecosystem_beside_package(w):                 # L205, D18
    r = ok(w.release("libz", "2.0", eco="heron"), 201)
    assert r == {"release": {"ecosystem": "heron", "package": "libz", "version": "2.0",
                             "day": 0, "requires": []}}  # S3: L407
    ok(w.release("libz", "1.9", eco="heron"), 201)
    rng = [{"introduced": None, "fixed": "2.0"}]
    want = {"advisory": {"advisory_id": "A1", "ecosystem": "heron", "package": "libz",
                         "ranges": rng, "severity": 95, "likelihood": 10,
                         "published_day": 0, "exploited_day": None,
                         "amended_day": None, "withdrawn_day": None}}  # S4: L511, L512
    assert ok(w.advise("A1", ranges=rng, severity=95, likelihood=10, eco="heron"), 201) == want
    assert ok(w.ops.get("/advisories/A1")) == want
    flagged = ok(w.flag("A1", 1))["advisory"]
    assert flagged["ecosystem"] == "heron" and flagged["exploited_day"] == 1
    dep = ok(w.scan("d3", 1, {("heron", "libz"): "1.9"}))["deployment"]
    assert dep["packages"] == [{"ecosystem": "heron", "package": "libz", "version": "1.9"}]
    assert w.deployment("d3", w.t1)["packages"] == dep["packages"]
    ex = w.exposures()
    assert ex == [{"deployment_id": "d3", "advisory_id": "A1", "ecosystem": "heron",
                   "package": "libz", "version": "1.9", "opened_day": 1, "fix_by": 8,
                   "exploited": True, "overdue": False, "via": ["libz"],
                   "accepted_until": None}]  # S3: L411, S4: L566
    assert ok(w.t1.get("/exposures"))["exposures"] == ex
    p = ok(w.plan(1, 3), 201)["plan"]
    assert p == {"day": 1, "slots": 3, "upgrades": [
        {"deployment_id": "d3", "ecosystem": "heron", "package": "libz", "version": "2.0"}]}
    y = ok(w.yank("libz", "1.9", 2, eco="heron"))
    assert y == {"yank": {"ecosystem": "heron", "package": "libz", "version": "1.9", "day": 2}}


def test_same_name_in_two_ecosystems_is_two_packages(w):            # L201, L204
    ok(w.release("libz", "1.0.0", eco="wren"), 201)
    ok(w.release("libz", "1.0.0", eco="crane"), 201)
    ok(w.release("libz", "1.0.0"), 201)
    ok(w.release("libz", "1.0", eco="heron"), 201)
    ok(w.release("libz", "2.0.0", eco="wren"), 201)
    # both in one scan; the same (ecosystem, package) twice is 422
    ok(w.scan("d3", 0, {("wren", "libz"): "1.0.0", ("crane", "libz"): "1.0.0",
                        ("plain", "libz"): "1.0.0", ("heron", "libz"): "1.0"}))
    body = {"day": 0, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
                                   {"ecosystem": "wren", "package": "libz",
                                    "version": "2.0.0"}]}
    err(w.scanner.post("/deployments/d1/scans", body), 422, "validation_failed")
    body = {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"},
                                   {"ecosystem": "plain", "package": "libz",
                                    "version": "1.0.0"}]}
    err(w.scanner.post("/deployments/d1/scans", body), 422, "validation_failed")
    # an advisory on wren libz exposes only the wren package
    ok(w.advise("AW", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}], eco="wren"), 201)
    ex = w.exposures()
    assert [(e["advisory_id"], e["ecosystem"], e["version"]) for e in ex] == \
        [("AW", "wren", "1.0.0")]
    ok(w.advise("AC", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}], eco="crane"), 201)
    ok(w.advise("AP", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}]), 201)
    assert [(e["advisory_id"], e["ecosystem"]) for e in w.exposures()] == \
        [("AC", "crane"), ("AP", "plain"), ("AW", "wren")]
    # a plan touches each package separately (one upgrade per deployment and package)
    p = ok(w.plan(0, 10), 201)["plan"]
    assert p["upgrades"] == [{"deployment_id": "d3", "ecosystem": "wren", "package": "libz",
                              "version": "2.0.0"}]


def test_packages_order_ecosystem_then_name(w):                     # L206, L043
    rows = [("wren", "a"), ("plain", "b"), ("heron", "aa"), ("crane", "zz"), ("plain", "a-b"),
            ("plain", "a1"), ("crane", "a"), ("heron", "z")]
    first = {"plain": "1.0.0", "wren": "1.0.0", "heron": "1.0", "crane": "1.0"}
    running = {}
    for eco, name in rows:
        ok(w.release(name, first[eco], eco=eco), 201)
        running[(eco, name)] = first[eco]
    got = ok(w.scan("d2", 3, running))["deployment"]["packages"]
    assert [(p["ecosystem"], p["package"]) for p in got] == sorted(running)
    assert [(p["ecosystem"], p["package"]) for p in got] == [
        ("crane", "a"), ("crane", "zz"), ("heron", "aa"), ("heron", "z"), ("plain", "a-b"),
        ("plain", "a1"), ("plain", "b"), ("wren", "a")]


def fleet_with_ecosystems(w):
    """Exposures on d1, d10, d2, d3 across the four ecosystems."""
    vs = {"plain": ("1.0.0", "2.0.0"), "wren": ("1.0.0", "2.0.0"), "heron": ("1.0", "2.0"),
          "crane": ("1.0", "2.0")}
    for eco, (a, b) in vs.items():
        ok(w.release("libz", a, eco=eco), 201)
        ok(w.release("libz", b, eco=eco), 201)
        ok(w.advise(f"A-{eco}", ranges=[{"introduced": a, "fixed": b}], eco=eco), 201)
    scans = {"d1": ["plain", "wren"], "d10": ["heron"], "d2": ["crane", "plain", "heron"],
             "d3": ["wren", "crane", "plain", "heron"]}
    for dep, ecos in scans.items():
        ok(w.scan(dep, 0, {(e, "libz"): vs[e][0] for e in ecos}))
    return scans


@pytest.mark.parametrize("eco", ["plain", "wren", "heron", "crane"])
def test_exposures_ecosystem_filter(w, eco):                        # L207
    scans = fleet_with_ecosystems(w)
    every = w.exposures()
    assert len(every) == sum(len(v) for v in scans.values())
    want = [e for e in every if e["ecosystem"] == eco]
    assert want and w.exposures(ecosystem=eco) == want
    # with deployment_id, limit and after
    assert ok(w.ops.get("/exposures", params={"ecosystem": eco, "deployment_id": "d3"}))[
        "exposures"] == [e for e in want if e["deployment_id"] == "d3"]
    page = ok(w.ops.get("/exposures", params={"ecosystem": eco, "limit": 1}))
    assert page["exposures"] == want[:1] and page["has_more"] == (len(want) > 1)
    first = want[0]
    page = ok(w.ops.get("/exposures", params={
        "ecosystem": eco, "after": f"{first['deployment_id']}/{first['advisory_id']}"}))
    assert page["exposures"] == want[1:] and page["has_more"] is False
    # teams see their own only
    t1 = [e for e in want if e["deployment_id"] in ("d1", "d3")]
    assert ok(w.t1.get("/exposures", params={"ecosystem": eco}))["exposures"] == t1


def test_has_more_with_ecosystem_filter(w):                          # L207, L146
    fleet_with_ecosystems(w)
    plain = w.exposures(ecosystem="plain")             # d1, d2, d3
    page = ok(w.ops.get("/exposures", params={"ecosystem": "plain", "limit": 3}))
    assert page == {"exposures": plain, "has_more": False}
    page = ok(w.ops.get("/exposures", params={"ecosystem": "plain", "limit": 2}))
    assert page == {"exposures": plain[:2], "has_more": True}
    # crane: d2 and d3 only; other ecosystems' exposures follow d3/A-crane unfiltered, but
    # has_more is about the filtered list
    crane = w.exposures(ecosystem="crane")
    assert [e["deployment_id"] for e in crane] == ["d2", "d3"]
    page = ok(w.ops.get("/exposures", params={"ecosystem": "crane", "limit": 2}))
    assert page == {"exposures": crane, "has_more": False}
    page = ok(w.ops.get("/exposures", params={"ecosystem": "heron", "deployment_id": "d10"}))
    assert [e["deployment_id"] for e in page["exposures"]] == ["d10"]
    assert page["has_more"] is False


@pytest.mark.parametrize("bad", ["", "Plain", "npm", "plain ", "wren,heron", "%20"])
def test_exposures_bad_ecosystem_422(w, bad):                       # L208, D17
    err(w.ops.get("/exposures", params={"ecosystem": bad}), 422, "validation_failed")
    err(w.t1.get("/exposures", params={"ecosystem": bad}), 422, "validation_failed")


def test_exposures_repeated_ecosystem_422(w):                        # L208, D5
    err(w.ops.get("/exposures?ecosystem=wren&ecosystem=wren"), 422, "validation_failed")


def test_exposures_precedence_404_before_ecosystem_422(w):          # L208, D19, D12
    err(w.ops.get("/exposures", params={"ecosystem": "nope", "deployment_id": "zz"}), 404,
        "not_found")
    err(w.t1.get("/exposures", params={"ecosystem": "nope", "deployment_id": "d2"}), 404,
        "not_found")
    err(w.t1.get("/exposures", params={"ecosystem": "wren", "deployment_id": "d2"}), 404,
        "not_found")
    err(w.ops.get("/exposures", params={"ecosystem": "nope", "deployment_id": "d1"}), 422,
        "validation_failed")
    err(w.ops.get("/exposures", params={"ecosystem": "wren", "limit": "0"}), 422,
        "validation_failed")
    err(w.ops.get("/exposures", params={"ecosystem": "wren", "after": "x"}), 422,
        "validation_failed")
    # auth first
    err(w.anon.get("/exposures", params={"ecosystem": "nope"}), 401, "unauthenticated")
    err(w.feed.get("/exposures", params={"ecosystem": "nope"}), 403, "forbidden")


def test_releases_and_advisories_per_ecosystem_independent(w):     # L201, L204, L104
    ok(w.release("libz", "1.0", eco="heron"), 201)
    err(w.release("libz", "1.0.0", eco="heron"), 409, "already_released")
    ok(w.release("libz", "1.0", eco="crane"), 201)
    err(w.release("libz", "1.0-0", eco="crane"), 409, "already_released")
    # advisory ids are global, not per ecosystem
    ok(w.advise("A1", eco="wren"), 201)
    err(w.advise("A1", eco="crane", ranges=[{"introduced": None, "fixed": None}]), 409,
        "already_exists")
    # an advisory needs no release yet, in any ecosystem (L103)
    ok(w.advise("A2", package="never", eco="crane",
                ranges=[{"introduced": "1~", "fixed": None}]), 201)

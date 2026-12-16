"""§10 plans and §1 rules 3–4: L003–L008, L150–L156."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok
from model import Model


def mirror(w):
    return Model(w.body)


def test_plan_shape_and_one_per_day(w):                               # L150, L153
    r = ok(w.plan(7, 12), 201)
    assert r == {"plan": {"day": 7, "slots": 12, "upgrades": []}}
    err(w.plan(7, 12), 409, "already_planned")
    err(w.plan(7, 3), 409, "already_planned")
    ok(w.plan(8, 0), 201)
    ok(w.plan(100, 1000), 201)
    err(w.plan(99, 1), 409, "stale_time")


@pytest.mark.parametrize("slots", [-1, 1001, 1.0, "1", True, None])
def test_plan_slots_validation(w, slots):                             # L151
    err(w.plan(0, slots), 422, "validation_failed")
    ok(w.plan(0, 1), 201)                                         # nothing was planned


def test_plan_closes_and_changes_nothing(w):                          # L150, L154, L155, L001
    w.ok_release("libz", "1.0.0", "1.1.0", "2.0.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}]), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    before = w.deployment("d3")
    r = ok(w.plan(1, 5), 201)["plan"]
    assert r["upgrades"] == [{"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "2.0.0"}]
    assert w.deployment("d3") == before                           # plan changes nothing
    assert len(w.exposures()) == 1                                # exposure still open


def test_plan_respects_windows(w):                                    # L003, L034
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1"), 201)
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {"libz": "1.0.0"}))
    # day 8: 8 mod 7 = 1 -> only d3 (every day) and d10 (windows [1])
    m = mirror(w)
    m.release("libz", "1.0.0", 0); m.release("libz", "2.0.0", 0)
    m.advise("A1", "libz", [{"introduced": "1.0.0", "fixed": "2.0.0"}], 50, 0)
    for d in ("d1", "d2", "d3", "d10"):
        m.scan(d, {"libz": "1.0.0"}, 0)
    p = ok(w.plan(8, 10), 201)["plan"]
    m.check_plan(p, 8, 10)
    assert sorted(u["deployment_id"] for u in p["upgrades"]) == ["d10", "d3"]
    # day 10: 10 mod 7 = 3 -> d2 and d3
    p = ok(w.plan(10, 10), 201)["plan"]
    assert sorted(u["deployment_id"] for u in p["upgrades"]) == ["d2", "d3"]
    # day 14: 14 mod 7 = 0 -> d1, d2, d3
    p = ok(w.plan(14, 10), 201)["plan"]
    assert sorted(u["deployment_id"] for u in p["upgrades"]) == ["d1", "d2", "d3"]


def test_plan_uses_windows_changed_same_day(w):                       # L119, L156
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1"), 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    ok(w.change("d1", 9, windows=[2]))                            # 9 mod 7 = 2
    p = ok(w.plan(9, 3), 201)["plan"]
    assert p["upgrades"] == [{"deployment_id": "d1", "ecosystem": "plain", "package": "libz", "version": "2.0.0"}]
    ok(w.change("d1", 14, windows=[3]))                           # 14 mod 7 = 0, no longer
    assert ok(w.plan(14, 3), 201)["plan"]["upgrades"] == []


def test_plan_only_newer_released_versions(w):                        # L005, L093
    # releases out of order; the only closing versions are older -> nothing to plan
    w.ok_release("libz", "3.0.0", "0.5.0", "2.5.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": None}]), 201)
    w.ok_release("libz", "2.0.0")
    ok(w.scan("d3", 0, {"libz": "2.0.0"}))
    p = ok(w.plan(0, 5), 201)["plan"]
    for u in p["upgrades"]:
        assert u["version"] in ("2.5.0", "3.0.0")
    # an unreleased fixed version is never planned
    ok(w.advise("A2", package="libq", ranges=[{"introduced": None, "fixed": "1.1.0"}]), 201)
    w.ok_release("libq", "1.0.0")
    ok(w.scan("d1", 1, {"libq": "1.0.0"}))
    p = ok(w.plan(7, 5), 201)["plan"]
    assert all(u["package"] != "libq" for u in p["upgrades"])


def test_plan_slot_limit_and_one_per_package(w):                      # L006, L007
    w.ok_release("libz", "1.0.0", "1.1.0", "1.2.0", "2.0.0")
    w.ok_release("libq", "1.0.0", "2.0.0")
    # three advisories on libz each closed by a different version
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.1.0"}], severity=90), 201)
    ok(w.advise("A2", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}], severity=80), 201)
    ok(w.advise("A3", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}], severity=70), 201)
    ok(w.advise("Q1", package="libq", ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}],
                severity=60), 201)
    for d in ("d1", "d2", "d3", "d10"):
        ok(w.scan(d, 0, {"libz": "1.0.0", "libq": "1.0.0"}))
    m = mirror(w)
    for v in ("1.0.0", "1.1.0", "1.2.0", "2.0.0"):
        m.release("libz", v, 0)
    m.release("libq", "1.0.0", 0); m.release("libq", "2.0.0", 0)
    m.advise("A1", "libz", [{"introduced": "1.0.0", "fixed": "1.1.0"}], 90, 0)
    m.advise("A2", "libz", [{"introduced": "1.0.0", "fixed": "1.2.0"}], 80, 0)
    m.advise("A3", "libz", [{"introduced": "1.0.0", "fixed": "2.0.0"}], 70, 0)
    m.advise("Q1", "libq", [{"introduced": "1.0.0", "fixed": "2.0.0"}], 60, 0)
    for d in ("d1", "d2", "d3", "d10"):
        m.scan(d, {"libz": "1.0.0", "libq": "1.0.0"}, 0)
    # day 0: d1, d2, d3 in window -> 6 closable (dep, pkg) pairs
    p = ok(w.plan(0, 4), 201)["plan"]
    m.check_plan(p, 0, 4)
    assert len(p["upgrades"]) == 4
    p = ok(w.plan(7, 100), 201)["plan"]                            # fill rule
    m.check_plan(p, 7, 100)
    assert len(p["upgrades"]) == 6
    p = ok(w.plan(14, 0), 201)["plan"]
    assert p["upgrades"] == []


def test_plan_fill_rule_counts_any_closing_version(w):                # L008
    # the newest release does not close (it is inside a second range); an intermediate one does
    w.ok_release("libz", "1.0.0", "1.5.0", "3.0.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": "1.5.0"},
                              {"introduced": "2.0.0", "fixed": None}]), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    p = ok(w.plan(0, 2), 201)["plan"]
    assert p["upgrades"] == [{"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "1.5.0"}]


def test_plan_with_no_closable_exposure_may_be_empty(w):              # L008
    w.ok_release("libz", "1.0.0", "1.1.0")
    ok(w.advise("A1", ranges=[{"introduced": "1.0.0", "fixed": None}]), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    p = ok(w.plan(0, 3), 201)["plan"]
    for u in p["upgrades"]:                                       # allowed but not required
        assert u == {"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "1.1.0"}


def test_plan_fill_after_carrying_out(w):                             # L008, L155
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1", severity=95), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    p = ok(w.plan(0, 1), 201)["plan"]
    assert len(p["upgrades"]) == 1
    # the team carries it out and the scanner reports it the same day
    ok(w.scan("d3", 0, {"libz": "2.0.0"}))
    assert w.exposures() == []
    assert ok(w.plan(1, 5), 201)["plan"]["upgrades"] == []        # nothing left to close


def test_plan_without_upgrade_carry_out_keeps_exposure(w):            # L001, L155
    w.ok_release("libz", "1.0.0", "2.0.0")
    ok(w.advise("A1", severity=95), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    ok(w.plan(0, 1), 201)
    ok(w.release("libz", "2.1.0", 3), 201)
    assert w.deployment("d3")["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    assert len(w.exposures()) == 1
    p = ok(w.plan(3, 1), 201)["plan"]
    assert len(p["upgrades"]) == 1                                # fill rule again


def test_plan_unknown_package_versions_from_other_packages(w):        # L004, L005
    w.ok_release("libz", "1.0.0")
    w.ok_release("libq", "5.0.0")
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": "5.0.0"}]), 201)
    ok(w.scan("d3", 0, {"libz": "1.0.0"}))
    # libq 5.0.0 is not a libz release; nothing may be planned for libz
    assert ok(w.plan(0, 5), 201)["plan"]["upgrades"] == []

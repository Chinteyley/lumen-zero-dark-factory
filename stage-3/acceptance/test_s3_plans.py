"""Stage 3 plans: rule 3's requirement clauses and the replaced rule 4 (L420-L426), the spec's
worked example (L424), and the stage-3 starting policy (L470-L475, with ACCEPT_STARTING=1
against a service started with PLANNER_POLICY=starting).

Every plan is also checked against the stage-3 model (model3.Model3.check_plan)."""
from __future__ import annotations

import os

import pytest

import helpers as h
from helpers import ok, req
from model3 import Model3

STARTING = os.environ.get("ACCEPT_STARTING") == "1"
ALL = [0, 1, 2, 3, 4, 5, 6]


def fleet(n):
    return {"teams": [{"team_id": "t1", "token": h.T1}, {"team_id": "t2", "token": h.T2}],
            "deployments": [{"deployment_id": f"d{i + 1}", "team_id": "t1",
                             "criticality": 1 + i % 5, "windows": ALL} for i in range(n)],
            "feed_token": h.FEED, "scanner_token": h.SCANNER, "ops_token": h.OPS}


class Both:
    """Each event goes to the service and to the stage-3 model."""

    def __init__(self, body):
        self.w = h.World(body)
        self.m = Model3(body)

    def close(self):
        self.w.close()

    def rel(self, pkg, v, requires=(), eco="plain", day=0):
        ok(self.w.release(pkg, v, day, eco=eco, requires=list(requires)), 201)
        self.m.release((eco, pkg), v, day, list(requires))

    def adv(self, adv_id, pkg, fixed, introduced=None, eco="plain", severity=50, day=0):
        ranges = [{"introduced": introduced, "fixed": fixed}]
        ok(self.w.advise(adv_id, package=pkg, ranges=ranges, severity=severity, eco=eco,
                         day=day), 201)
        self.m.advise(adv_id, (eco, pkg), ranges, severity, day)

    def scan(self, dep, running, eco="plain", day=0):
        run = {(eco, p) if isinstance(p, str) else p: v for p, v in running.items()}
        ok(self.w.scan(dep, day, run))
        self.m.scan(dep, run, day)

    def yank(self, pkg, v, eco="plain", day=0):
        ok(self.w.yank(pkg, v, day, eco=eco))
        self.m.yank((eco, pkg), v, day)

    def freeze(self, dep, frm, until, day=0):
        ok(self.w.freeze(dep, frm, until, day), 201)
        self.m.freeze(dep, frm, until, day)

    def plan(self, day, slots):
        p = ok(self.w.plan(day, slots), 201)["plan"]
        self.m.accept(day)
        self.m.check_plan(p, day, slots)
        return p


@pytest.fixture
def b():
    both = Both(fleet(4))
    yield both
    both.close()


def ups(plan):
    return sorted((u["deployment_id"], u["ecosystem"], u["package"], u["version"])
                  for u in plan["upgrades"])


def worked_example(b, eco="plain", deps=("d1",), v=("1.0.0", "1.1.0", "2.0.0")):
    """L424: libz, api, worker at 1.0.0; clients require libz below 1.1.0; the advisory covers
    libz below 1.1.0; api 2.0.0 needs libz >= 1.1.0; worker 2.0.0 needs [1.1.0, 2.0.0)."""
    one, fix, two = v
    for x in v:
        b.rel("libz", x, eco=eco)
    b.rel("api", one, [req("libz", None, fix)], eco=eco)
    b.rel("worker", one, [req("libz", None, fix)], eco=eco)
    b.rel("api", two, [req("libz", fix, None)], eco=eco)
    b.rel("worker", two, [req("libz", fix, two)], eco=eco)
    b.adv("A1", "libz", fix, eco=eco, severity=95)
    for d in deps:
        b.scan(d, {"libz": one, "api": one, "worker": one}, eco=eco)


# --- the worked example (L424) --------------------------------------------------------------

@pytest.mark.parametrize("slots", [3, 4, 10])
def test_worked_example_three_slots_closes(b, slots):                   # L424, L422, L423
    worked_example(b)
    p = b.plan(1, slots)
    assert ups(p) == [("d1", "plain", "api", "2.0.0"), ("d1", "plain", "libz", "1.1.0"),
                      ("d1", "plain", "worker", "2.0.0")]


@pytest.mark.parametrize("slots", [0, 1, 2])
def test_worked_example_two_slots_no_set_fits(b, slots):                # L424, L425
    worked_example(b)
    p = b.plan(1, slots)
    assert p["upgrades"] == [], "no rule-3 set fits fewer than three plain slots"
    assert len(b.w.exposures()) == 1


def test_worked_example_carried_out_closes(b):                          # L424, L001
    worked_example(b)
    p = b.plan(1, 3)
    b.scan("d1", {"libz": "1.1.0", "api": "2.0.0", "worker": "2.0.0"}, day=2)
    assert p["upgrades"] and b.w.exposures() == []


def test_worked_example_wren_shares_slots_across_deployments(b):         # L424, L250, L423
    worked_example(b, eco="wren", deps=("d1", "d2", "d3"))
    p = b.plan(1, 3)
    assert ups(p) == sorted((d, "wren", pkg, ver) for d in ("d1", "d2", "d3")
                            for pkg, ver in (("api", "2.0.0"), ("libz", "1.1.0"),
                                             ("worker", "2.0.0")))


def test_worked_example_wren_two_slots_empty(b):                         # L424
    worked_example(b, eco="wren", deps=("d1", "d2"))
    assert b.plan(1, 2)["upgrades"] == []


def test_worked_example_heron_spellings(b):                             # L424, D31, L213
    worked_example(b, eco="heron", v=("1.0", "1.1", "2.0"))
    # the scan writes the same versions differently; the release requirements still apply
    b.scan("d1", {"libz": "1.0.0", "api": "0!1", "worker": "1.0.0.0"}, eco="heron", day=1)
    assert b.plan(1, 2)["upgrades"] == []
    p = b.plan(2, 3)
    assert ups(p) == [("d1", "heron", "api", "2.0"), ("d1", "heron", "libz", "1.1"),
                      ("d1", "heron", "worker", "2.0")]


def test_worked_example_frozen_or_out_of_window(b):                      # L423, L275, L003
    worked_example(b)
    b.freeze("d1", 1, 1)
    assert b.plan(1, 3)["upgrades"] == []
    ok(b.w.change("d1", 2, windows=[5]))
    b.m.change("d1", 2, windows=[5])
    assert b.plan(2, 3)["upgrades"] == []                   # day 2 not in windows


def test_worked_example_yanked_client_blocks(b):                        # L265, L423
    worked_example(b)
    b.yank("worker", "2.0.0")
    assert b.plan(1, 10)["upgrades"] == []


def test_worked_example_newer_worker_admits_libz_2(b):                   # L423
    worked_example(b)
    b.rel("worker", "3.0.0", [req("libz", "2.0.0", None)])
    p = b.plan(1, 3)
    got = ups(p)
    assert len(got) == 3 and {g[2] for g in got} == {"api", "libz", "worker"}
    assert got in ([("d1", "plain", "api", "2.0.0"), ("d1", "plain", "libz", "1.1.0"),
                    ("d1", "plain", "worker", "2.0.0")],
                   [("d1", "plain", "api", "2.0.0"), ("d1", "plain", "libz", "2.0.0"),
                    ("d1", "plain", "worker", "3.0.0")])


# --- rule 3's clauses (L420, L421, L425, L426) ----------------------------------------------

def test_libz_alone_breaks_dependant(b):                                 # L425, L421
    b.rel("libz", "1.0.0")
    b.rel("libz", "1.1.0")
    b.rel("api", "1.0.0", [req("libz", None, "1.1.0")])
    b.adv("A1", "libz", "1.1.0")
    b.scan("d1", {"libz": "1.0.0", "api": "1.0.0"})
    assert b.plan(1, 50)["upgrades"] == []


def test_dependant_range_picks_the_version_it_allows(b):                 # L421, L423
    b.rel("libz", "1.0.0")
    b.rel("libz", "3.0.0")
    b.rel("libz", "2.0.0")
    b.rel("api", "1.0.0", [req("libz", "1.0.0", "3.0.0")])
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0", "api": "1.0.0"})
    assert ups(b.plan(1, 1)) == [("d1", "plain", "libz", "2.0.0")]


def test_dependant_that_is_not_run_does_not_constrain(b):               # L421, L426
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0")
    b.rel("api", "1.0.0", [req("libz", None, "2.0.0")])
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0"})                        # api released, not run
    b.scan("d2", {"libz": "1.0.0", "api": "1.0.0"})
    assert ups(b.plan(1, 5)) == [("d1", "plain", "libz", "2.0.0")]


def test_target_requirement_on_package_not_run_fails(b):                 # L420, L409
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0", [req("zlib")])
    b.rel("zlib", "1.0.0")
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0"})
    assert b.plan(1, 5)["upgrades"] == []
    b.rel("libz", "2.5.0", day=2)
    assert ups(b.plan(2, 5)) == [("d1", "plain", "libz", "2.5.0")]


def test_target_requirement_needs_second_upgrade(b):                     # L420, L422, L423
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0", [req("zlib", "2.0.0", None)])
    b.rel("zlib", "1.0.0")
    b.rel("zlib", "2.0.0")
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0", "zlib": "1.0.0"})
    # with one slot libz cannot move (zlib alone closes nothing, so it is optional)
    assert all(u["package"] != "libz" for u in b.plan(1, 1)["upgrades"])
    assert ups(b.plan(2, 2)) == [("d1", "plain", "libz", "2.0.0"),
                                 ("d1", "plain", "zlib", "2.0.0")]


def test_target_requirement_already_holding(b):                         # L420
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0", [req("zlib", "1.0.0", "2.0.0")])
    b.rel("zlib", "1.0.0")
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0", "zlib": "1.0.0"})
    assert ups(b.plan(1, 1)) == [("d1", "plain", "libz", "2.0.0")]


def test_broken_requirement_between_unmoved_packages_ignored(b):         # L426
    b.rel("libz", "1.0.0")
    b.rel("libz", "1.5.0")
    b.rel("api", "1.0.0", [req("libz", None, "1.1.0")])
    b.rel("other", "1.0.0")
    b.rel("other", "2.0.0")
    b.adv("A1", "other", "2.0.0")
    b.scan("d1", {"libz": "1.5.0", "api": "1.0.0", "other": "1.0.0"})   # api already broken
    assert ups(b.plan(1, 1)) == [("d1", "plain", "other", "2.0.0")]


def test_requirement_checked_per_deployment(b):                          # L420-L422
    b.rel("libz", "1.0.0")
    b.rel("libz", "1.1.0")
    b.rel("api", "1.0.0", [req("libz", None, "1.1.0")])
    b.adv("A1", "libz", "1.1.0")
    b.scan("d1", {"libz": "1.0.0", "api": "1.0.0"})
    b.scan("d2", {"libz": "1.0.0"})
    assert ups(b.plan(1, 5)) == [("d2", "plain", "libz", "1.1.0")]


def test_yanked_running_release_still_constrains(b):                    # D31, L421
    b.rel("libz", "1.0.0")
    b.rel("libz", "1.1.0")
    b.rel("api", "1.0.0", [req("libz", None, "1.1.0")])
    b.yank("api", "1.0.0")
    b.adv("A1", "libz", "1.1.0")
    b.scan("d1", {"libz": "1.0.0", "api": "1.0.0"})
    assert b.plan(1, 5)["upgrades"] == []


def test_cycle_upgrades_together(b):                                    # L422, L423
    b.rel("a", "1.0.0", [req("b", None, "2.0.0")])
    b.rel("b", "1.0.0", [req("a", None, "2.0.0")])
    b.rel("a", "2.0.0", [req("b", "2.0.0", None)])
    b.rel("b", "2.0.0", [req("a", "2.0.0", None)])
    b.adv("A1", "a", "2.0.0")
    b.scan("d1", {"a": "1.0.0", "b": "1.0.0"})
    assert b.plan(1, 1)["upgrades"] == []
    assert ups(b.plan(2, 2)) == [("d1", "plain", "a", "2.0.0"), ("d1", "plain", "b", "2.0.0")]


def test_unfixable_bundle_does_not_block_other_work(b):                  # L423
    worked_example(b)
    b.rel("other", "1.0.0")
    b.rel("other", "2.0.0")
    b.adv("A2", "other", "2.0.0", severity=10)
    b.scan("d2", {"other": "1.0.0"})
    assert ups(b.plan(1, 2)) == [("d2", "plain", "other", "2.0.0")]
    p = b.plan(2, 4)
    assert len(p["upgrades"]) == 4


# --- the starting policy (L470-L475) --------------------------------------------------------

starting = pytest.mark.skipif(not STARTING, reason="needs ACCEPT_STARTING=1 "
                              "(service started with PLANNER_POLICY=starting)")


@starting
def test_starting_oldest_version_rule_3_allows(b):                      # L471
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0", [req("zlib")])
    b.rel("libz", "3.0.0")
    b.rel("libz", "2.5.0")
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0"})
    assert ups(b.plan(1, 5)) == [("d1", "plain", "libz", "2.5.0")]


@starting
def test_starting_walk_then_set_for_first_exposure(b):                  # L472-L475
    worked_example(b)                                    # A1 severity 95 on d1 (crit 1)
    b.rel("other", "1.0.0")
    b.rel("other", "2.0.0")
    b.adv("A2", "other", "2.0.0", severity=10)
    b.scan("d2", {"other": "1.0.0"})
    # walk 1 passes A1 over (no single upgrade) and adds other; walk 2 adds nothing; the
    # set for A1 needs three more slots
    assert ups(b.plan(1, 3)) == [("d2", "plain", "other", "2.0.0")]
    assert ups(b.plan(2, 4)) == [("d1", "plain", "api", "2.0.0"),
                                 ("d1", "plain", "libz", "1.1.0"),
                                 ("d1", "plain", "worker", "2.0.0"),
                                 ("d2", "plain", "other", "2.0.0")]


@starting
def test_starting_fewest_upgrades_set(b):                               # L474
    b.rel("libz", "1.0.0")
    b.rel("libz", "2.0.0", [req("zlib", "2.0.0", None)])
    b.rel("libz", "3.0.0", [req("zlib", "2.0.0", None), req("xlib", "2.0.0", None)])
    for p in ("zlib", "xlib"):
        b.rel(p, "1.0.0")
        b.rel(p, "2.0.0")
    b.adv("A1", "libz", "2.0.0")
    b.scan("d1", {"libz": "1.0.0", "zlib": "1.0.0", "xlib": "1.0.0"})
    assert ups(b.plan(1, 5)) == [("d1", "plain", "libz", "2.0.0"),
                                 ("d1", "plain", "zlib", "2.0.0")]

"""The planner's cached input views (S1-CORE-PERF): after any write they must equal views
built from scratch, and views already handed to a plan must never change afterwards."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import FEED, OPS, Client  # noqa: E402  pylint: disable=wrong-import-position


def from_scratch(state, day=0):
    """The planner inputs built directly from the state, as before caching."""
    deployments = {d: {"criticality": row["criticality"], "windows": row["windows"],
                       "packages": dict(row["packages"]), "team_id": row["team_id"],
                       "last_scan_day": max((s.day for _, s in row["scans"]), default=None),
                       "recent_attempts": {},
                       "frozen": any(a <= day <= b for a, b in row["freezes"])}
                   for d, row in state.deployments.items()}
    for past, moves in sorted(state.plan_sources.items()):
        if 0 < day - past <= 2:
            for dep, package, version in moves:
                deployments[dep]["recent_attempts"][package] = (past, version)
    from app.state import fix_by
    advisories = {a: {"package": row["package"], "ranges": list(row["parsed"]),
                      "severity": row["severity"], "likelihood": row["likelihood"],
                      "published_day": row["published_day"],
                      "exploited_day": row["exploited_day"]}
                  for a, row in state.advisories.items() if row["withdrawn_day"] is None}
    exposures = sorted(({"deployment_id": d, "advisory_id": a,
                         "package": state.advisories[a]["package"],
                         "opened_day": opened,
                         "fix_by": fix_by(opened, state.advisories[a]["severity"]),
                         "accepted": any(lo <= day <= hi for lo, hi in
                                         state.acceptances.get((d, a), ()))}
                        for d, row in state.deployments.items()
                        for a, opened in row["history"][-1].opened.items()),
                       key=lambda e: (e["deployment_id"], e["advisory_id"]))
    releases = {p: [x for x in v if (p, x) not in state.yanked]
                for p, v in state.releases.items()}
    requires = {}
    for (p, x), needs in state.requires.items():      # every release, yanked included (D36)
        requires.setdefault(p, {})[x] = needs
    return deployments, advisories, exposures, releases, requires


def normalised(inputs):
    """Inputs with the exposure list in a fixed order (the planner ignores the order)."""
    deployments, advisories, exposures, releases, requires = inputs
    return deployments, advisories, sorted(
        exposures, key=lambda e: (e["deployment_id"], e["advisory_id"])), releases, requires


@pytest.fixture
def c(tmp_path):
    """A reset service with libz 1.0.0–1.2.0 and A1 published."""
    client = Client(tmp_path / "data")
    client.reset()
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        client.release(version)
    client.advise()
    return client


WRITES = [
    lambda c: c.release("1.3.0"),
    lambda c: c.release("2.0.0", package="abc"),
    lambda c: c.post("/releases", FEED, {"package": "abc", "version": "2.1.0", "day": 0,
                                         "requires": [{"package": "libz", "range": {
                                             "introduced": "1.1.0", "fixed": None}}]}),
    lambda c: c.post("/yanks", FEED, {"package": "abc", "version": "2.1.0", "day": 0}),
    lambda c: c.scan("d1", libz="1.0.0"),
    lambda c: c.scan("d2", libz="1.1.0"),
    lambda c: c.scan("d1", libz="1.2.0"),
    lambda c: c.scan("d3"),
    lambda c: c.advise("A2", ranges=[{"introduced": None, "fixed": "1.2.0"}], severity=95),
    lambda c: c.post("/advisories/A1/exploited", FEED, {"day": 0}),
    lambda c: c.post("/deployments/d1/changes", OPS, {"day": 0, "criticality": 5}),
    lambda c: c.post("/deployments/d2/changes", OPS, {"day": 0, "windows": [1]}),
    lambda c: c.plan(0, 3),
    lambda c: c.post("/advisories/A1/amendments", FEED, {"day": 0, "severity": 91}),
    lambda c: c.post("/acceptances", OPS, {"deployment_id": "d2", "advisory_id": "A1",
                                          "day": 0, "until": 0}),
    lambda c: c.post("/advisories/A2/withdrawal", FEED, {"day": 0}),
]


def test_cached_views_track_every_write(c):
    state = c.service.book.state
    for write in WRITES:
        handed = state.planner_inputs(0)
        kept = copy.deepcopy(handed)
        write(c)
        state = c.service.book.state
        assert normalised(state.planner_inputs(0)) == normalised(from_scratch(state))
        assert handed == kept          # a view given to an earlier plan never changes


def test_views_after_restart_and_import(c, tmp_path):
    for write in WRITES:
        write(c)
    before = normalised(c.service.book.state.planner_inputs(0))
    c.restart()
    assert normalised(c.service.book.state.planner_inputs(0)) == before
    _, document = c.call("GET", "/_test/export")
    other = Client(tmp_path / "other")
    assert other.call("POST", "/_test/import", body=document)[0] == 204
    assert normalised(other.service.book.state.planner_inputs(0)) == before


def test_d50_live_and_forced_plan_sources_survive_corrections(c, tmp_path, monkeypatch):
    """A retry is measured against what the planner knew before each move (D50)."""
    from app import planner
    from app.versions import key

    lib = ("plain", "libz")
    other = ("heron", "libz")
    first, second, target = [key("plain", v) for v in ("1.0.0", "1.1.0", "1.2.0")]
    old = key("heron", "0!2.0")
    for version in ("2.0", "3.0"):
        assert c.post("/releases", FEED, {"day": 0, "ecosystem": "heron",
                                          "package": "libz", "version": version})[0] == 201

    observed = {}

    def choose(day, slots, deployments, advisories, exposures, releases, requires):
        observed[day] = deployments
        moves = [("d3", lib, target)]
        if day == 10:
            moves.append(("d3", other, key("heron", "3.0")))
        return moves

    from helpers import SCANNER
    monkeypatch.setattr(planner, "make_plan", choose)
    assert c.post("/deployments/d3/scans", SCANNER, {"day": 8, "packages": [
        {"package": "libz", "version": "1.0.0"},
        {"package": "libz", "ecosystem": "heron", "version": "0!2.0"}]})[0] == 200
    assert c.plan(10, 2)[0] == 201
    assert observed[10]["d2"]["team_id"] == "t2"
    assert observed[10]["d2"]["last_scan_day"] is None
    assert all(view["recent_attempts"] == {} for view in observed[10].values())
    assert observed[10]["d3"]["last_scan_day"] == 8
    # This late scan changes the historical version on day 10, after the first plan.
    assert c.scan("d3", day=9, libz="1.2.0")[0] == 200
    assert c.scan("d3", day=11, libz="1.1.0")[0] == 200
    assert c.plan(11, 1)[0] == 201
    assert c.scan("d3", day=11, libz="1.2.0")[0] == 200
    assert c.scan("d3", day=10, libz="1.0.0")[0] == 200
    assert observed[11]["d3"]["recent_attempts"] == {lib: (10, first), other: (10, old)}
    assert observed[11]["d3"]["packages"] == {lib: second}
    assert observed[10]["d3"]["packages"] == {lib: first, other: old}

    def verify(client):
        state = client.service.book.state
        view = state.planner_inputs(12)[0]["d3"]
        assert view["last_scan_day"] == 11 and view["packages"] == {lib: target}
        assert view["recent_attempts"] == {lib: (11, second), other: (10, old)}
        assert state.planner_inputs(13)[0]["d3"]["recent_attempts"] == {lib: (11, second)}
        assert state.planner_inputs(14)[0]["d3"]["recent_attempts"] == {}
        assert view["recent_attempts"] == {lib: (11, second), other: (10, old)}
        assert state.planner_inputs(12)[0]["d1"]["recent_attempts"] == {}

    def unexpected_replan(*args):
        pytest.fail("forced replay invoked the planner")

    verify(c)
    monkeypatch.setattr(planner, "make_plan", unexpected_replan)
    c.restart()
    verify(c)
    document = c.call("GET", "/_test/export")[1]
    restored = Client(tmp_path / "restored")
    assert restored.call("POST", "/_test/import", body=document)[0] == 204
    verify(restored)
    restored.restart()
    verify(restored)


def test_d50_late_scan_changes_last_scan_but_not_plan_reference(c):
    assert c.scan("d3", day=0, libz="1.0.0")[0] == 200
    assert c.plan(day=4)[1]["plan"]["upgrades"]
    state = c.service.book.state
    original = state.planner_inputs(5)[0]["d3"]
    assert original["last_scan_day"] == 0
    assert c.scan("d3", day=3, libz="1.1.0")[0] == 200
    corrected = state.planner_inputs(5)[0]["d3"]
    assert corrected["last_scan_day"] == 3
    assert corrected["packages"] == {("plain", "libz"): (1, 1, 0)}
    assert corrected["recent_attempts"] == {("plain", "libz"): (4, (1, 0, 0))}
    assert original["last_scan_day"] == 0
    assert original["packages"] == {("plain", "libz"): (1, 0, 0)}

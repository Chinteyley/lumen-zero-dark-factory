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
                       "packages": dict(row["packages"]),
                       "frozen": any(a <= day <= b for a, b in row["freezes"])}
                   for d, row in state.deployments.items()}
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

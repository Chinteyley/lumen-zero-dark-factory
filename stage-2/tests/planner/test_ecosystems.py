"""Stage 2 rules for shared slots, releases, freezes and the reference walk."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

STAGE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STAGE))
sys.path.insert(0, os.environ.get("EXPOSURE_SIM",
                                  "/Users/Shared/dark-factory/starfield-buildathon-2026/challenges/exposure/test"))
from app import planner

try:
    from world_2 import order
except ModuleNotFoundError as exc:
    if exc.name != "world_2":
        raise
    from app.versions import key as order


def fleet(eco, versions, *, criticalities=(3, 3, 3), freeze=()):
    package = eco, "libz"
    keys = [order(eco, text) for text in versions]
    deployments = {str(i): {"criticality": c, "windows": frozenset({1}),
                             "frozen": i in freeze, "packages": {package: keys[0]}}
                   for i, c in enumerate(criticalities)}
    advisories = {"A": {"package": package, "ranges": [(None, keys[1])], "severity": 50,
                         "likelihood": 0, "published_day": 0, "exploited_day": None}}
    exposures = [{"deployment_id": d, "package": package, "advisory_id": "A",
                  "opened_day": 0, "fix_by": 90} for d in deployments]
    return deployments, advisories, exposures, {package: keys}


@pytest.mark.parametrize("policy", [planner.starting_policy, planner.improved_policy])
@pytest.mark.parametrize("eco,versions", [
    ("plain", ["1.9.0", "1.10.0", "2.0.0"]),
    ("wren", ["1.0.0-rc.1", "1.0.0-2", "1.0.0+build.3"]),
    ("heron", ["1.0rc5", "1.0", "1.0.post1"]),
    ("crane", ["1.0~rc1", "1.0", "1.0-2"]),
])
def test_slots_and_freezes(policy, eco, versions):
    state = fleet(eco, versions, criticalities=(5, 4, 1), freeze={0})
    p = eco, "libz"
    # First fixed release is yanked. Scans can also still show yanked releases.
    state[-1][p] = state[-1][p][2:]
    target = order(eco, versions[-1])
    expected = [("1", p, target)] if eco == "plain" else [("1", p, target), ("2", p, target)]
    assert policy(8, 1, *state) == expected
    assert policy(8, 2, *state) == [("1", p, target), ("2", p, target)]
    state[-1][p].clear()
    assert policy(8, 2, *state) == []


def test_starting_continues_after_full_and_skips_incompatible_exposure():
    deps, advs, rows, releases = fleet("heron", ["1", "2", "3", "4", "5"])
    p = "heron", "libz"
    v1, v2, v3, v4, v5 = releases[p]
    deps["0"]["packages"][p] = v3
    deps["1"]["packages"][p] = v2
    # First deployment only has B, the second only C. The last has C and A.
    advs["B"] = dict(advs["A"], ranges=[(v3, v4)], severity=90)
    advs["C"] = dict(advs["A"], ranges=[(v1, v3), (v4, v5)], severity=75)
    rows[0]["advisory_id"] = "B"
    rows[1]["advisory_id"] = "C"
    rows.append(dict(rows[2], advisory_id="C"))
    # 4 is paid, 3 and 5 are not. C cannot be closed with 4 but A can.
    assert planner.starting_policy(1, 1, deps, advs, rows, releases) == [
        ("0", p, v4), ("2", p, v4)]
    # With two slots C gets the older paid closer 3.
    assert planner.starting_policy(1, 2, deps, advs, rows, releases) == [
        ("0", p, v4), ("1", p, v3), ("2", p, v3)]


def test_ecosystems_never_share_slots_and_group_gain_beats_single_gain():
    deps, advs, rows, releases = fleet("heron", ["1", "2"], criticalities=(3, 3))
    other = "crane", "libz"
    releases[other] = [order("crane", "1"), order("crane", "2")]
    deps["0"]["packages"][other] = releases[other][0]
    advs["B"] = dict(advs["A"], package=other, severity=80, ranges=[(None, releases[other][1])])
    rows.append(dict(rows[0], advisory_id="B", package=other))
    args = deps, advs, rows, releases
    assert planner.starting_policy(1, 1, *args) == [("0", other, releases[other][1])]
    target = order("heron", "2.0.0")
    assert planner.improved_policy(1, 1, *args) == [
        ("0", ("heron", "libz"), target), ("1", ("heron", "libz"), target)]
    for policy in (planner.starting_policy, planner.improved_policy):
        assert len(policy(1, 2, *args)) == 3


def test_longer_wait_breaks_a_tie_without_overriding_much_greater_risk():
    deps, advs, rows, releases = fleet("plain", ["1.0.0", "2.0.0"], criticalities=(2, 2))
    deps["0"]["windows"] = frozenset(range(7))
    # Both can upgrade today. The second deployment must otherwise wait a week.
    args = (1, 1, deps, advs, rows, releases)
    assert planner.starting_policy(*args)[0][0] == "0"
    assert planner.improved_policy(*args)[0][0] == "1"
    deps["0"]["criticality"] = 5
    assert planner.improved_policy(*args)[0][0] == "0"


def test_likelihood_credit_only_for_later_days_before_exploitation():
    # 403 per mille discounted to 100. The known current-day loss is exact.
    assert planner.credit(10, 403, None, 10, 0, 1) == 10_000
    assert planner.credit(10, 403, None, 10, 0, 2) == 10_000 + 19_000
    assert planner.credit(10, 403, 0, 10, 0, 2) == 200_000

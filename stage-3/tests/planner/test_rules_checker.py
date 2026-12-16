"""tools/check_plan_rules.py must pass a correct planner and catch each way a planner can break
rules 3 and 4 of spec §1. Runs the checker against the in-process model."""
from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

STAGE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STAGE))
sys.path.insert(0, str(STAGE / "tools"))

import check_plan_rules  # noqa: E402  pylint: disable=wrong-import-position
from app import planner  # noqa: E402  pylint: disable=wrong-import-position

REAL = planner.make_plan


def run_checker(trials=12):
    service = check_plan_rules.ModelService()
    for trial in range(trials):
        check_plan_rules.Checker(service, random.Random(f"mut:{trial}"), 20).run()


def outside_windows(day, slots, deployments, advisories, exposures, releases, requires):
    plan = REAL(day, slots, deployments, advisories, exposures, releases, requires)
    for did, d in sorted(deployments.items()):
        if day % 7 not in d["windows"]:
            for package, running in sorted(d["packages"].items()):
                later = [v for v in releases.get(package, ()) if v > running]
                if later and len(plan) < slots:
                    return plan + [(did, package, later[-1])]
    return plan


def not_newer(day, slots, deployments, advisories, exposures, releases, requires):
    plan = REAL(day, slots, deployments, advisories, exposures, releases, requires)
    return [(d, p, deployments[d]["packages"][p]) for d, p, _ in plan]


def twice(day, slots, deployments, advisories, exposures, releases, requires):
    plan = REAL(day, slots, deployments, advisories, exposures, releases, requires)
    return plan + plan[:1] if plan and slots > len(plan) else plan


def over_slots(day, slots, deployments, advisories, exposures, releases, requires):
    return REAL(day, slots + 1, deployments, advisories, exposures, releases, requires)


def short_fill(day, slots, deployments, advisories, exposures, releases, requires):
    return REAL(day, slots, deployments, advisories, exposures, releases, requires)[:-1]


def not_run(day, slots, deployments, advisories, exposures, releases, requires):
    plan = REAL(day, slots, deployments, advisories, exposures, releases, requires)
    for did, d in sorted(deployments.items()):
        if day % 7 in d["windows"]:
            for package, versions in sorted(releases.items()):
                if package not in d["packages"] and versions and len(plan) < slots:
                    return plan + [(did, package, versions[-1])]
    return plan


@pytest.mark.parametrize("policy", ["starting", "improved"])
def test_checker_passes_the_real_planner(monkeypatch, policy):
    monkeypatch.setenv("PLANNER_POLICY", policy)
    run_checker()


@pytest.mark.parametrize("mutant, rule", [
    (outside_windows, "rule 3"), (not_newer, "rule 3"), (twice, "rule 3"),
    (over_slots, "rule 3"), (short_fill, "rule 4"), (not_run, "rule 3")])
def test_checker_catches_a_broken_planner(monkeypatch, mutant, rule):
    monkeypatch.setattr(planner, "make_plan", mutant)
    with pytest.raises(check_plan_rules.Violation, match=rule):
        run_checker()

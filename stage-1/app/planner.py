"""The plan of a day (spec §10): which upgrades to make with the day's slots.

A pure function over plain data, called by the service core under its state lock:

    make_plan(day, slots, deployments, advisories, exposures, releases)
        -> [(deployment_id, package, version_tuple), ...]   in plan order

deployments: {deployment_id: {"criticality": int, "windows": frozenset[int],
                              "packages": {package: (M, m, p)}}}   values in force on `day`
advisories:  {advisory_id: {"package": str, "ranges": [(intro or None, fixed or None), ...],
                            "severity": int, "likelihood": int, "published_day": int,
                            "exploited_day": int or None}}
exposures:   the open exposures, [{"deployment_id", "advisory_id", "package", "opened_day",
                                   "fix_by"}, ...]
releases:    {package: ascending list of version tuples}

Every policy here satisfies rules 3 and 4 of spec §1 on its own:
- rule 3: only deployments whose windows hold `day % 7`, only packages they run, only released
  versions newer than the running one, at most `slots` upgrades, one per deployment+package;
- rule 4: it stops short of `slots` only when no open exposure on a windowed deployment, on a
  deployment+package not yet upgraded, has a released newer version outside its ranges.

`PLANNER_POLICY=starting` selects the starting policy of spec §14 exactly (the baseline);
anything else selects the improved policy. Inputs are never mutated; output is deterministic.
All arithmetic is on integers (spec §1).
"""
from __future__ import annotations

import os
from bisect import bisect_right

EXPLOITED_FACTOR = 10      # spec §11
OVERDUE_FACTOR = 5         # spec §11


def inside(version, ranges) -> bool:
    """Whether `version` lies inside any of `ranges` (spec §3)."""
    for introduced, fixed in ranges:
        if (introduced is None or version >= introduced) and (fixed is None or version < fixed):
            return True
    return False


def weight(criticality: int, severity: int, exploited_day, fix_by: int, day: int) -> int:
    """An open exposure's weight on `day` (spec §11)."""
    w = criticality * severity
    if exploited_day is not None and exploited_day <= day:
        w *= EXPLOITED_FACTOR
    if day > fix_by:
        w *= OVERDUE_FACTOR
    return w


def newer(releases, package: str, running) -> list:
    """The released versions of `package` newer than `running`, oldest first."""
    versions = releases.get(package, ())
    return versions[bisect_right(versions, running):]


# --- the starting policy (spec §14) --------------------------------------------------------

def starting_policy(day, slots, deployments, advisories, exposures, releases) -> list:
    """Spec §14, exactly: rank closable exposures on windowed deployments by weight (highest
    first; ties by lower deployment_id, then lower advisory_id) and give each deployment+package
    not yet upgraded the oldest newer release outside every range of that advisory."""
    weekday = day % 7
    oldest_closer: dict = {}       # (advisory_id, running) -> version or None
    ranked = []
    for e in exposures:
        deployment_id, advisory_id, package = e["deployment_id"], e["advisory_id"], e["package"]
        deployment = deployments.get(deployment_id)
        if deployment is None or weekday not in deployment["windows"]:
            continue
        running = deployment["packages"].get(package)
        advisory = advisories.get(advisory_id)
        if running is None or advisory is None:
            continue
        key = (advisory_id, running)
        if key not in oldest_closer:
            ranges = advisory["ranges"]
            oldest_closer[key] = next(
                (v for v in newer(releases, package, running) if not inside(v, ranges)), None)
        target = oldest_closer[key]
        if target is None:
            continue
        w = weight(deployment["criticality"], advisory["severity"], advisory["exploited_day"],
                   e["fix_by"], day)
        ranked.append((-w, deployment_id, advisory_id, package, target))
    ranked.sort()
    plan, done = [], set()
    for _, deployment_id, _, package, target in ranked:
        if len(plan) >= slots:
            break
        if (deployment_id, package) in done:
            continue
        done.add((deployment_id, package))
        plan.append((deployment_id, package, target))
    return plan


# --- the improved policy ----------------------------------------------------------------------

def improved_policy(day, slots, deployments, advisories, exposures, releases) -> list:
    """The default policy. For now the starting policy; replaced once measured (see
    tools/measure_loss.py)."""
    return starting_policy(day, slots, deployments, advisories, exposures, releases)


def make_plan(day, slots, deployments, advisories, exposures, releases) -> list:
    """The upgrades of the plan for `day` with `slots` slots, in plan order."""
    if slots <= 0:
        return []
    policy = starting_policy if os.environ.get("PLANNER_POLICY") == "starting" \
        else improved_policy
    return policy(day, slots, deployments, advisories, exposures, releases)

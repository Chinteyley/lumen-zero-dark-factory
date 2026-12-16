"""Stage 2 test oracle. Enumerate releases directly, without the production
planner's endpoint indexes, sparse tables or cached slot searches."""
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
    """Literal stage 2 walk, checking the cost of each possible target."""
    ranked = []
    for e in exposures:
        did, aid = e["deployment_id"], e["advisory_id"]
        dep, adv = deployments[did], advisories[aid]
        if day % 7 in dep["windows"] and not dep.get("frozen"):
            w = weight(dep["criticality"], adv["severity"], adv["exploited_day"],
                       e["fix_by"], day)
            ranked.append((-w, did, aid))
    paid, done, plan = set(), set(), []
    for _, did, aid in sorted(ranked):
        adv = advisories[aid]
        p = adv["package"]
        if (did, p) in done:
            continue
        for v in releases.get(p, ()):
            slot = (did, p, v) if p[0] == "plain" else (p, v)
            if slot not in paid and len(paid) >= slots:
                continue
            if v > deployments[did]["packages"][p] and not inside(v, adv["ranges"]):
                plan.append((did, p, v))
                paid.add(slot)
                done.add((did, p))
                break
    return plan


# --- the improved policy ----------------------------------------------------------------------

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))      # spec §9: severity floor, days to fix
HORIZON = 7             # days of weight an upgrade is credited with: one window cycle
GAP_POWER = 0           # weight of the wait until the deployment's next window (0: ignored)
PREFER_NEWEST = True    # among equally good targets, the newest (outside more future ranges)
USE_LIKELIHOOD = False  # credit later days of an unexploited advisory with its likelihood


def days_to_fix(severity: int) -> int:
    """Days from opening to fix-by (spec §9)."""
    return next(days for floor, days in BANDS if severity >= floor)


def credit(severity, likelihood, exploited_day, fix_by, day, horizon) -> int:
    """An exposure's weight (spec §11) summed over `horizon` days from `day`, per unit of
    criticality, in thousandths: today's weight exactly, and on later days the same factors with
    the ×5 overdue factor switching on after `fix_by`. With USE_LIKELIHOOD, later days of an
    advisory not yet exploited also count its exploitation at `likelihood` per mille (off by
    default: it measured worse, see tools/sweep.py)."""
    exploited = exploited_day is not None and exploited_day <= day
    today = severity * 1000 * (EXPLOITED_FACTOR if exploited else 1) * \
        (OVERDUE_FACTOR if day > fix_by else 1)
    later = horizon - 1
    if later <= 0:
        return today
    # later days d+1 .. d+later; those after fix_by are overdue
    overdue = max(0, min(later, day + later - fix_by))
    days = (later - overdue) + OVERDUE_FACTOR * overdue
    per_day = 1000 * EXPLOITED_FACTOR if exploited else \
        1000 + (EXPLOITED_FACTOR - 1) * likelihood * USE_LIKELIHOOD
    return today + severity * per_day * days


def next_window_gap(windows, day) -> int:
    """Days from `day` to the deployment's next window day after it (1..7)."""
    return next(k for k in range(1, 8) if (day + k) % 7 in windows)


def improved_policy(day, slots, deployments, advisories, exposures, releases) -> list:  # pylint: disable=too-many-locals,too-many-branches
    """Upgrade by total risk removed. Each windowed deployment+package with an open exposure that
    a newer release closes is a candidate. Its target is the newer release that removes the most
    weight: the open exposures it closes minus the exposures it would open (advisories whose
    ranges contain it), each credited with its weight over the coming days. Candidates are taken
    by that value, highest first; any closable candidate left once value runs out still gets an
    upgrade while slots remain (rule 4)."""
    weekday = day % 7
    by_package: dict = {}
    for advisory_id in sorted(advisories):
        by_package.setdefault(advisories[advisory_id]["package"], []).append(advisory_id)
    pairs: dict = {}
    for e in exposures:
        deployment = deployments.get(e["deployment_id"])
        if deployment is None or deployment.get("frozen") or weekday not in deployment["windows"] or \
                e["package"] not in deployment["packages"] or e["advisory_id"] not in advisories:
            continue
        pairs.setdefault((e["deployment_id"], e["package"]), []).append(e)
    containing: dict = {}      # (package, version) -> frozenset of advisory ids containing it
    fresh: dict = {}           # advisory id -> credit of an exposure opened today

    def contains(package, version):
        key = (package, version)
        if key not in containing:
            containing[key] = frozenset(a for a in by_package.get(package, ())
                                        if inside(version, advisories[a]["ranges"]))
        return containing[key]

    def fresh_credit(advisory_id):
        if advisory_id not in fresh:
            a = advisories[advisory_id]
            fresh[advisory_id] = credit(a["severity"], a["likelihood"], a["exploited_day"],
                                        day + days_to_fix(a["severity"]), day, HORIZON)
        return fresh[advisory_id]

    ranked = []
    for (deployment_id, package), held in pairs.items():
        deployment = deployments[deployment_id]
        running = deployment["packages"][package]
        open_credit = {}
        for e in held:
            a = advisories[e["advisory_id"]]
            open_credit[e["advisory_id"]] = credit(a["severity"], a["likelihood"],
                                                   a["exploited_day"], e["fix_by"], day, HORIZON)
        best = None
        for target in newer(releases, package, running):
            inside_target = contains(package, target)
            closed = [a for a in open_credit if a not in inside_target]
            if not closed:
                continue
            value = sum(open_credit[a] for a in closed) - \
                sum(fresh_credit(a) for a in inside_target if a not in open_credit)
            if best is None or value > best[0] or (value == best[0] and PREFER_NEWEST):
                best = (value, target)
        if best is None:
            continue
        value = best[0] * deployment["criticality"]
        if GAP_POWER:
            value = value * next_window_gap(deployment["windows"], day) ** GAP_POWER
        ranked.append((-value, deployment_id, package, best[1]))
    slots_by_key = {}
    for cost, d, p, v in sorted(ranked):
        key = (d, p, v) if p[0] == "plain" else (p, v)
        slots_by_key.setdefault(key, []).append((cost, d, p, v))
    take = []
    for members in slots_by_key.values():
        if len(slots_by_key) >= slots:
            members = [m for m in members if m[0] <= 0] or members[:1]
        take.append((sum(m[0] for m in members), members))
    return [(d, p, v) for _, d, p, v in sorted(
        m for _, rows in sorted(take)[:slots] for m in rows)]


def make_plan(day, slots, deployments, advisories, exposures, releases) -> list:
    """The upgrades of the plan for `day` with `slots` slots, in plan order."""
    if slots <= 0:
        return []
    policy = starting_policy if os.environ.get("PLANNER_POLICY") == "starting" \
        else improved_policy
    return policy(day, slots, deployments, advisories, exposures, releases)

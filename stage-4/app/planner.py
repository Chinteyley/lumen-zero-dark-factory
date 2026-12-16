"""The plan of a day (spec §10): which upgrades to make with the day's slots.

A pure function over plain data, called by the service core under its state lock:

    make_plan(day, slots, deployments, advisories, exposures, releases, requires=None)
        -> [(deployment_id, package, version_key), ...]   in plan order

deployments: {deployment_id: {"criticality": int, "windows": frozenset[int],
                              "frozen": bool, "packages": {package: version_key}}}   values in force on `day`
             Optional per deployment: team_id, last_scan_day and recent_attempts.
             The latter maps each package to (latest attempt day in the previous
             two days, version running just before that plan as known then).
advisories:  {advisory_id: {"package": (ecosystem, name), "ranges": [(intro or None, fixed or None), ...],
                            "severity": int, "likelihood": int, "published_day": int,
                            "exploited_day": int or None}}
exposures:   the open exposures, [{"deployment_id", "advisory_id", "package", "opened_day",
                                   "fix_by", "accepted": bool}, ...]
releases:    {package: ascending keys of all non-yanked releases}

requires:    {package: {version_key: ((required_package, (lo, hi)), ...)}} including yanks

Every policy respects simultaneous upgrades. A move must satisfy every dependency
incident to a changed package. If slots remain, no further set of upgrades of one
deployment may close an unaccepted open exposure within the budget.

`PLANNER_POLICY=starting` selects the starting policy of spec §14 exactly (the baseline);
anything else selects the improved policy. Inputs are never mutated; output is deterministic.
All arithmetic is on integers (spec §1).
"""
from __future__ import annotations

import os
from heapq import heappop, heappush
from bisect import bisect_left, bisect_right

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


def newer(releases, package, running) -> list:
    """The released versions of `package` newer than `running`, oldest first."""
    versions = releases.get(package, ())
    return versions[bisect_right(versions, running):]


def outside_points(versions, ranges) -> list:
    """For `oldest_outside`: the indexes of `versions` (ascending) that are the first at or
    after some range's `fixed` and lie outside every range, ascending."""
    points = set()
    for _, fixed in ranges:
        if fixed is not None:
            at = bisect_left(versions, fixed)
            if at < len(versions) and not inside(versions[at], ranges):
                points.add(at)
    return sorted(points)


def oldest_outside(versions, running, ranges, points=None):
    """The oldest of `versions` (ascending) newer than `running` that lies outside every range,
    or None. Only a few versions can be it: the first one newer than `running`, or else, for some
    range, the first version at or after its `fixed` (a version right after one inside a range
    that is itself outside that range must be at or after the range's `fixed`). `points` are
    those of `outside_points(versions, ranges)`, which depend only on the advisory."""
    first = bisect_right(versions, running)
    if first >= len(versions):
        return None
    if not inside(versions[first], ranges):
        return versions[first]
    if points is None:
        points = outside_points(versions, ranges)
    at = bisect_right(points, first)
    return versions[points[at]] if at < len(points) else None


# --- the starting policy (spec §14) --------------------------------------------------------

def starting_policy(day, slots, deployments, advisories, exposures, releases, requires=None) -> list:
    """Spec §14, exactly: rank closable exposures on windowed deployments by weight (highest
    first; ties by lower deployment_id, then lower advisory_id) and give each deployment+package
    not yet upgraded the oldest newer release outside every range of that advisory
    that fits. Once full, only previously selected shared versions can fit."""
    weekday = day % 7
    oldest_closer: dict = {}       # (advisory_id, running) -> version or None
    points: dict = {}              # advisory_id -> outside_points of its package's releases
    ranked = []
    # Advisories for the same package with identical ranges have exactly
    # the same closing sets. Only the highest-ranked one can win a walk.
    equivalents, group, first_row = {}, {}, {}
    if has_dependencies(requires):
        for aid, a in advisories.items():
            key = (a["package"], tuple(a["ranges"]))
            group[aid] = equivalents.setdefault(key, len(equivalents))
    for e in exposures:
        if e.get("accepted"):
            continue
        deployment_id, advisory_id, package = e["deployment_id"], e["advisory_id"], e["package"]
        deployment = deployments.get(deployment_id)
        if deployment is None or deployment.get("frozen") or weekday not in deployment["windows"]:
            continue
        running = deployment["packages"].get(package)
        advisory = advisories.get(advisory_id)
        if running is None or advisory is None:
            continue
        key = (advisory_id, running)
        if key not in oldest_closer:
            versions = releases.get(package, ())
            if advisory_id not in points:
                points[advisory_id] = outside_points(versions, advisory["ranges"])
            oldest_closer[key] = oldest_outside(versions, running, advisory["ranges"],
                                                points[advisory_id])
        target = oldest_closer[key]
        if target is None:
            continue
        w = weight(deployment["criticality"], advisory["severity"], advisory["exploited_day"],
                   e["fix_by"], day)
        row = (-w, deployment_id, advisory_id, package, target)
        if group:
            key = (deployment_id, group[advisory_id])
            if row < first_row.setdefault(key, row):
                first_row[key] = row
        else:
            ranked.append(row)
    if group:
        return walk(sorted(first_row.values()), deployments, advisories,
                    _Plan(slots, releases, requires))
    ranked.sort()
    plan, done, shared = [], set(), {}
    used = 0
    shared_points = {}
    for _, deployment_id, advisory_id, package, target in ranked:
        if (deployment_id, package) in done:
            continue
        if package[0] == "plain":
            if used == slots:
                continue
            used += 1
        elif used < slots:
            targets = shared.setdefault(package, [])
            at = bisect_left(targets, target)
            if at == len(targets) or targets[at] != target:
                targets.insert(at, target)
                used += 1
        else:
            targets = shared.get(package)
            if not targets or target > targets[-1]:
                continue
            # The paid sets never change after the budget is spent.
            ranges = advisories[advisory_id]["ranges"]
            if advisory_id not in shared_points:
                shared_points[advisory_id] = outside_points(targets, ranges)
            running = deployments[deployment_id]["packages"][package]
            target = oldest_outside(targets, running, ranges, shared_points[advisory_id])
            if target is None:
                continue
        done.add((deployment_id, package))
        plan.append((deployment_id, package, target))
    return plan


# --- the improved policy ----------------------------------------------------------------------

AGGREGATE = True  # rank by all gains in the slot (False: largest single gain only)
BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))      # spec §9: severity floor, days to fix
HORIZON = 7             # days of weight an upgrade is credited with: one window cycle
GAP_POWER = 0           # weight of the wait until the deployment's next window (0: ignored)
GAP_BONUS = 5           # percent per extra day before another chance to upgrade
LIKELIHOOD_PERCENT = 25  # share of reported likelihood credited within the horizon


def days_to_fix(severity: int) -> int:
    """Days from opening to fix-by (spec §9)."""
    return next(days for floor, days in BANDS if severity >= floor)


def credit(severity, likelihood, exploited_day, fix_by, day, horizon) -> int:
    """An exposure's weight (spec §11) summed over `horizon` days from `day`, per unit of
    criticality, in thousandths: today's weight exactly, and on later days the same factors with
    the ×5 overdue factor switching on after `fix_by`. For later days, use a discounted
    likelihood. Charging the entire reported chance of exploitation immediately
    overstates the near-term value of an unexploited advisory (tools/MEASUREMENTS.md)."""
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
        1000 + (EXPLOITED_FACTOR - 1) * (likelihood * LIKELIHOOD_PERCENT // 100)
    return today + severity * per_day * days


def next_window_gap(windows, day) -> int:
    """Days from `day` to the deployment's next window day after it (1..7)."""
    return next(k for k in range(1, 8) if (day + k) % 7 in windows)


class _PackageView:  # pylint: disable=too-few-public-methods
    """One package's releases grouped into blocks for a plan.

    Which advisories contain a version changes only at the range endpoints (`introduced`,
    `fixed`) of the package's advisories. A block is a run of consecutive releases between two
    endpoints: every release in it is contained by the same advisories, so it suffices to
    evaluate its newest release (`reps[b]`). `intervals[a]` lists the blocks [lo, hi) inside
    advisory a; `fresh_sum[b]` is the credit of the exposures upgrading to block b would open
    if none were open; `argmin(x, y)` is the block in [x, y] with the least `fresh_sum`, the
    newest on a tie (a sparse table)."""

    def __init__(self, versions, advisory_ids, advisories, fresh_credit):
        endpoints = sorted({point for a in advisory_ids for r in advisories[a]["ranges"]
                            for point in r if point is not None})
        reps, last_segment = [], None
        for v in versions:
            segment = bisect_right(endpoints, v)
            if reps and segment == last_segment:
                reps[-1] = v
            else:
                reps.append(v)
                last_segment = segment
        self.reps = reps
        count = len(reps)
        self.intervals = {}
        diff = [0] * (count + 1)
        for a in advisory_ids:
            spans = sorted((0 if lo is None else bisect_left(reps, lo),
                            count if hi is None else bisect_left(reps, hi))
                           for lo, hi in advisories[a]["ranges"])
            merged = []
            for lo, hi in spans:
                if lo >= hi:
                    continue
                if merged and lo <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], hi)
                else:
                    merged.append([lo, hi])
            self.intervals[a] = merged
            if merged:
                credit_a = fresh_credit(a)
                for lo, hi in merged:
                    diff[lo] += credit_a
                    diff[hi] -= credit_a
        fresh_sum, running_total = [], 0
        for b in range(count):
            running_total += diff[b]
            fresh_sum.append(running_total)
        self.fresh_sum = fresh_sum
        # sparse table of argmin over fresh_sum, ties to the larger index
        table = [list(range(count))]
        width = 1
        while 2 * width <= count:
            prev = table[-1]
            row = []
            for i in range(count - 2 * width + 1):
                left, right = prev[i], prev[i + width]
                row.append(right if fresh_sum[right] <= fresh_sum[left] else left)
            table.append(row)
            width *= 2
        self.table = table

    def argmin(self, x, y):
        """The block in [x, y] with the least fresh_sum; the newest on a tie."""
        level = (y - x + 1).bit_length() - 1
        left, right = self.table[level][x], self.table[level][y - (1 << level) + 1]
        return right if self.fresh_sum[right] <= self.fresh_sum[left] else left


def retry_discounts(day, deployments):
    """Estimate which attempts may still be pending, using only reported data.

    A missing scan could mean either failure or a late report. Give unchanged
    attempts half credit for two days. If no targeted package changed on a
    team with at least two deployments in yesterday's plan, give the entire
    team one-tenth credit today instead. These are ranking hints only.
    """
    retries, targeted, changed = set(), {}, set()
    for did, dep in deployments.items():
        team = dep.get("team_id")
        if team is None or "last_scan_day" not in dep:
            continue
        last = dep["last_scan_day"]
        for package, (when, before) in dep.get("recent_attempts", {}).items():
            if not day - 2 <= when < day:
                continue
            unchanged = dep["packages"].get(package) == before
            if when == day - 1:
                targeted.setdefault(team, set()).add(did)
                if not unchanged:
                    changed.add(team)
            if unchanged and last is not None and last <= when:
                retries.add((did, package))
    stalled = {team for team, ids in targeted.items() if len(ids) >= 2 and team not in changed}
    return retries, stalled


def improved_policy(day, slots, deployments, advisories, exposures, releases, requires=None) -> list:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Upgrade by total risk removed. Each windowed deployment+package with an open exposure that
    a newer release closes is a candidate. Its target is the newer release that removes the most
    weight: the open exposures it closes minus the exposures it would open (advisories whose
    ranges contain it), each credited with its weight over the coming days; the newest such
    release on a tie. Candidates sharing a slot are ranked together. Any closable candidate
    left once value runs out still gets an upgrade while slots remain (rule 4).

    The target search runs over blocks of releases (see _PackageView) rather than every release:
    for a candidate with open advisories O, upgrading to block b is worth
        sum(c_a for a in O) - fresh_sum[b] - sum(c_a - f_a for a in O if b inside a)
    which is constant between the interval ends of O's advisories, so each such piece needs only
    its block with the least fresh_sum."""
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
    fresh: dict = {}           # advisory id -> credit of an exposure opened today

    def fresh_credit(advisory_id):
        if advisory_id not in fresh:
            a = advisories[advisory_id]
            fresh[advisory_id] = credit(a["severity"], a["likelihood"], a["exploited_day"],
                                        day + days_to_fix(a["severity"]), day, HORIZON)
        return fresh[advisory_id]

    # A missed window can add up to six extra days of exposure. Give the
    # wait a modest influence so a much greater risk can still take precedence.
    priority = {}
    for deployment_id, package in pairs:
        if deployment_id not in priority:
            d = deployments[deployment_id]
            gap = next_window_gap(d["windows"], day)
            priority[deployment_id] = d["criticality"] * (100 + GAP_BONUS * (gap - 1))
            if GAP_POWER:
                priority[deployment_id] *= gap ** GAP_POWER

    retries, stalled = retry_discounts(day, deployments)
    views: dict = {}
    open_credit: dict = {}     # (advisory id, fix_by) -> credit of an open exposure
    ranked = []
    for (deployment_id, package), held in pairs.items():
        # Only unaccepted exposures can require a move. Keep accepted ones
        # in the sweep so that retaining one doesn't incur fresh risk.
        opened = sum(1 for e in held if not e.get("accepted"))
        if not opened:
            continue
        deployment = deployments[deployment_id]
        running = deployment["packages"][package]
        if package not in views:
            views[package] = _PackageView(releases.get(package, ()),
                                          by_package.get(package, ()), advisories, fresh_credit)
        view = views[package]
        count = len(view.reps)
        start = bisect_right(view.reps, running)
        if start >= count:
            continue
        total = 0
        events = []                # (block, change of correction, change of containing count)
        intervals = view.intervals
        for e in held:
            advisory_id = e["advisory_id"]
            key = (advisory_id, e["fix_by"])
            counted = 0 if e.get("accepted") else 1
            c = open_credit.get(key) if counted else 0
            if c is None:
                a = advisories[advisory_id]
                c = open_credit[key] = credit(a["severity"], a["likelihood"],
                                              a["exploited_day"], e["fix_by"], day, HORIZON)
            total += c
            correction = c - fresh_credit(advisory_id)
            for lo, hi in intervals[advisory_id]:
                if hi <= start:
                    continue
                events.append((lo if lo > start else start, correction, counted))
                events.append((hi, -correction, -counted))
        events.sort()
        best = None
        correction_now = contained = 0
        x, i, n = start, 0, len(events)
        while x < count:
            while i < n and events[i][0] == x:
                correction_now += events[i][1]
                contained += events[i][2]
                i += 1
            y = events[i][0] if i < n else count
            if contained < opened:         # closes at least one open exposure
                b = view.argmin(x, y - 1)
                value = total - view.fresh_sum[b] - correction_now
                if best is None or value >= best[0]:
                    best = (value, view.reps[b])
            x = y
        if best is None:
            continue
        value = best[0] * priority[deployment_id]
        if deployment.get("team_id") in stalled:
            value //= 10
        elif (deployment_id, package) in retries:
            value //= 2
        ranked.append((-value, deployment_id, package, best[1]))
    if has_dependencies(requires):
        return allocate_sets(day, ranked, deployments, advisories, pairs,
                             _Plan(slots, releases, requires))
    return allocate(slots, ranked)


def allocate(slots, ranked):
    """Pick slots by combined gain. A deployment/package belongs to just its best target's group.

    Do not add harmful upgrades to a full plan just because they would be free.
    With capacity remaining, all feasible pairs (even negative gains) must be
    included by rule 4. A group with only negative gains costs its least harmful
    member when filling the last slot.
    """
    groups = {}
    for candidate in ranked:
        _, deployment_id, package, target = candidate
        key = (package, target, deployment_id if package[0] == "plain" else None)
        groups.setdefault(key, []).append(candidate)
    if len(groups) < slots:
        chosen = sorted(ranked)
    else:
        def order(group):
            first = min(group)
            score = sum(min(0, row[0]) for row in group) if AGGREGATE else first[0]
            return (score or first[0], first)

        chosen = []
        for group in sorted(groups.values(), key=order)[:slots]:
            useful = [row for row in group if row[0] <= 0]
            chosen.extend(useful or [min(group)])
        chosen.sort()
    return [(d, p, target) for _, d, p, target in chosen]


def make_plan(day, slots, deployments, advisories, exposures, releases, requires=None) -> list:
    """The upgrades of the plan for `day` with `slots` slots, in plan order."""
    if slots <= 0:
        return []
    policy = starting_policy if os.environ.get("PLANNER_POLICY") == "starting" \
        else improved_policy
    return policy(day, slots, deployments, advisories, exposures, releases, requires)


def has_dependencies(requires):
    return requires and any(any(table.values()) for table in requires.values())


def holds(version, bounds):
    low, high = bounds
    return version is not None and (low is None or low <= version) and \
        (high is None or version < high)


class _Plan:
    """The paid slots and the moves already committed by this policy."""

    def __init__(self, slots, releases, requires):
        self.left = slots
        self.shared = {}
        self.moves = {}
        self.output = []
        self.releases = releases
        self.requires = requires
        # Among eligible targets, versions with the same requirements
        # and the same membership in every incoming range are interchangeable
        # for feasibility at a given slot price.
        bounds = {}
        for table in requires.values():
            for needs in table.values():
                for dep, (lo, hi) in needs:
                    bounds.setdefault(dep, set()).update((lo, hi))
        self.endpoints = {p: sorted(values - {None}) for p, values in bounds.items()}
        self.classes = {}

    def distinct(self, p, candidates):
        """Keep the first eligible version for each dependency class and price.

        The caller filters root targets by exposure closure before grouping.
        Any equal-class alternative satisfies precisely the same constraints
        in this deployment, and makes the same downstream choices affordable.
        """
        if p not in self.classes:
            edges = self.requires.get(p, {})
            cuts = self.endpoints.get(p, ())
            self.classes[p] = {v: (bisect_right(cuts, v), tuple(edges.get(v, ())))
                               for v in self.releases.get(p, ())}
        classes = self.classes[p]
        paid = self.shared.get(p, ())
        seen = set()
        for v in candidates:
            key = classes[v], v in paid
            if key not in seen:
                seen.add(key)
                yield v

    def add(self, did, bundle):
        self.moves.setdefault(did, {}).update(bundle)
        for p, v in bundle.items():
            if p[0] == "plain":
                self.left -= 1
            else:
                paid = self.shared.setdefault(p, set())
                if v not in paid:
                    self.left -= 1
                    paid.add(v)
            self.output.append((did, p, v))


class _Search:
    """A snapshot of one deployment, including earlier selections in the plan.

    A conflict touching a fixed version forces the other endpoint to change.
    If both are fixed the branch is impossible. Thus a search only branches
    on the version of a forced package, never on arbitrary subsets of packages.
    Untouched edges can be inconsistent and must not force changes.
    """

    def __init__(self, plan, did, deployment):
        self.plan = plan
        self.locked = plan.moves.get(did, {})
        self.current = {**deployment["packages"], **self.locked}
        self.incoming = {}
        for p, v in self.current.items():
            for dep, bounds in plan.requires.get(p, {}).get(v, ()):
                self.incoming.setdefault(dep, []).append((p, bounds))

    def singles(self, p):
        """Legal single moves in ascending version order."""
        versions = self.plan.releases.get(p, ())
        if not self.plan.left:
            if p[0] == "plain":
                return []
            versions = sorted(self.plan.shared.get(p, ()))
        needs = self.plan.requires.get(p, {})
        incoming = self.incoming.get(p, ())
        return [v for v in versions[bisect_right(versions, self.current[p]):]
                if all(holds(v, bounds) for _, bounds in incoming)
                and all(holds(self.current.get(q), r) for q, r in needs.get(v, ()))]

    def bundle(self, root, targets, *, minimum=False):
        """Add a closing target plus its forced companions within the residual budget.

        With minimum=True, keep the first smallest set in traversal order. Try
        targets oldest first, then the first forced package in package order,
        oldest version first. The default policy can stop at the first solution.
        """
        chosen = {}
        best = None
        plan = self.plan

        def visit(p, versions, forced, left):
            nonlocal best
            for v in plan.distinct(p, versions):
                cost = int(p[0] == "plain" or v not in plan.shared.get(p, ()))
                if cost > left:
                    continue
                pending = forced.copy()
                for src, bounds in self.incoming.get(p, ()):
                    if src not in chosen and not holds(v, bounds):
                        pending.add(src)
                # A chosen source supersedes its old outgoing edges. Check its
                # replacement edges even when the new version creates a cycle.
                if pending.intersection(self.locked) or any(
                        q == p and not holds(v, bounds)
                        for src, version in chosen.items()
                        for q, bounds in plan.requires.get(src, {}).get(version, ())):
                    continue
                for q, bounds in plan.requires.get(p, {}).get(v, ()):
                    if not holds(chosen.get(q, self.current.get(q)), bounds):
                        if q in chosen or q in self.locked or q not in self.current:
                            break
                        pending.add(q)
                else:
                    chosen[p] = v
                    if not pending:
                        best = chosen.copy()
                    elif best is None or len(chosen) + len(pending) < len(best):
                        # Check all forced packages before branching. A
                        # single pinned client can block a whole fan-out.
                        room = left - cost
                        for q in pending:
                            releases = plan.releases.get(q)
                            if not releases or releases[-1] <= self.current[q]:
                                break
                            if q not in plan.shared:
                                room -= 1
                                if room < 0:
                                    break
                        else:
                            nxt = min(pending)
                            pending.remove(nxt)
                            options = newer(plan.releases, nxt, self.current[nxt])
                            visit(nxt, options if minimum else reversed(options),
                                  pending, left - cost)
                    del chosen[p]
                    if best is not None and (not minimum or len(best) <= len(chosen) + 1):
                        return

        visit(root, targets, set(), plan.left)
        return best


def walk(ranked, deployments, advisories, plan):
    """Repeat the ranked walk after each addition without rescanning the fleet.

    Only the deployment just changed can gain a single move, except when
    capacity becomes zero, at which point only prepaid targets can be used.
    Keep each deployment's first single in a heap and rebuild on that transition.
    A failed set search stays failed: any later valid extension, together
    with intervening moves on that deployment, would have worked here too.
    """
    rows = {}
    for row in ranked:
        rows.setdefault(row[1], []).append(row)
    heap = []
    # Equal scans with the same moves have identical dependency constraints.
    # Intern the scan and move signatures so large fleets can share searches.
    scans, states, single_cache, bundle_cache = {}, {}, {}, {}
    scan_id = {}
    for did in rows:
        key = frozenset(deployments[did]["packages"].items())
        scan_id[did] = scans.setdefault(key, len(scans))

    def state_id(did):
        key = scan_id[did], frozenset(plan.moves.get(did, {}).items())
        return states.setdefault(key, len(states))

    def enqueue(did):
        search = None
        locked = plan.moves.get(did, {})
        singles = single_cache.setdefault(state_id(did), {})
        for rank, _, aid, p, _ in rows[did]:
            if p in locked:
                continue
            if p not in singles:
                if search is None:
                    search = _Search(plan, did, deployments[did])
                singles[p] = search.singles(p)
            if not singles[p]:
                continue
            running = deployments[did]["packages"][p]
            target = oldest_outside(singles[p], running, advisories[aid]["ranges"])
            if target is not None:
                heappush(heap, (rank, did, aid, p, target))
                return

    for did in rows:
        enqueue(did)
    sets = iter(ranked)
    while True:
        before = plan.left
        if heap:
            _, did, _, p, target = heappop(heap)
            plan.add(did, {p: target})
        else:
            for _, did, aid, p, first in sets:
                if p in plan.moves.get(did, {}):
                    continue
                remaining = len(deployments[did]["packages"]) - len(plan.moves.get(did, {}))
                # With enough slots for every remaining package, sharing
                # cannot affect either feasibility or the tie-break.
                cacheable = plan.left >= remaining
                key = state_id(did), aid
                if cacheable and key in bundle_cache:
                    bundle = bundle_cache[key]
                else:
                    search = _Search(plan, did, deployments[did])
                    versions = plan.releases[p]
                    targets = (v for v in versions[bisect_left(versions, first):]
                               if not inside(v, advisories[aid]["ranges"]))
                    bundle = search.bundle(p, targets, minimum=True)
                    if cacheable:
                        bundle_cache[key] = bundle
                if bundle:
                    plan.add(did, bundle)
                    break
            else:
                return plan.output
        if before and not plan.left:
            heap.clear()
            single_cache.clear()  # only paid versions are eligible now
            for did in rows:
                enqueue(did)
        else:
            enqueue(did)


def allocate_sets(day, ranked, deployments, advisories, pairs, plan):
    """Try the best risk-reducing target first, then any compatible closer.

    One pass is sufficient for rule 4. A later extension of a declined
    deployment/package would have been affordable at the time of its search.
    """
    groups = {}
    for row in ranked:
        _, did, p, target = row
        key = (p, target, did if p[0] == "plain" else None)
        groups.setdefault(key, []).append(row)

    def order(group):
        first = min(group)
        gain = sum(min(0, row[0]) for row in group) if AGGREGATE else first[0]
        # A plain fix always consumes another slot. A shared version
        # can clear a backlog on several deployments in a later window.
        # Discount its aggregated gain when comparing these two demands.
        if first[2][0] != "plain":
            gain //= 2
        return gain or first[0], first

    def closers(did, p, current, preferred):
        yield preferred
        held = [e for e in pairs[did, p] if not e.get("accepted")]
        for v in reversed(newer(plan.releases, p, current)):
            if v != preferred and any(not inside(v, advisories[e["advisory_id"]]["ranges"])
                                      for e in held):
                yield v

    for group in sorted(groups.values(), key=order):
        for cost, did, p, target in sorted(group):
            if p in plan.moves.get(did, {}) or (not plan.left and
                    (cost > 0 or p[0] == "plain" or p not in plan.shared)):
                continue
            search = _Search(plan, did, deployments[did])
            bundle = search.bundle(p, closers(did, p, search.current[p], target))
            if bundle:
                plan.add(did, bundle)
    extend_shared(day, deployments, advisories, plan)
    return plan.output


def extend_shared(day, deployments, advisories, plan):
    """Use already-paid versions only if they introduce no open advisory.

    Additional moves do not spend slots. A closing extension afterwards
    would also have been feasible at the end of allocate_sets' first pass,
    by including the same free moves on that deployment.
    """
    if not plan.shared:
        return
    by_package = {}
    for a in advisories.values():
        by_package.setdefault(a["package"], []).append(a["ranges"])
    clean = {}
    for p, targets in plan.shared.items():
        ranges = by_package.get(p, ())
        eligible = [v for v in sorted(targets, reverse=True)
                    if not any(inside(v, rs) for rs in ranges)]
        if eligible:
            clean[p] = eligible
    for did, deployment in sorted(deployments.items()):
        if deployment.get("frozen") or day % 7 not in deployment["windows"]:
            continue
        moved = plan.moves.get(did, {})
        for p, current in sorted(deployment["packages"].items()):
            if p in moved or p not in clean or current >= clean[p][0]:
                continue
            search = _Search(plan, did, deployment)
            for v in clean[p]:
                if v <= current:
                    break
                if all(holds(v, bounds) for _, bounds in search.incoming.get(p, ())) and all(
                        holds(search.current.get(q), bounds)
                        for q, bounds in plan.requires.get(p, {}).get(v, ())):
                    plan.add(did, {p: v})
                    break

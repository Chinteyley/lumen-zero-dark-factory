"""The fleet as the service knows it, and the commands that change it (spec §4–§11).

`State` is plain in-memory data with no I/O and no locking; the service layer serialises
access, checks tokens, idempotency keys and `stale_time`, and makes changes durable.
State refusals are raised as `Refusal` and stored for retries like any other answer.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import NamedTuple

from . import planner
from . import validation as v

FIX_BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))      # spec §9: severity floor, days to fix
EXPLOITED_FACTOR = 10                                     # spec §11
OVERDUE_FACTOR = 5                                        # spec §11


class Refusal(Exception):
    """A refusal with a status and an error code (spec §4)."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def fix_by(opened_day, severity):
    """The fix-by day of an exposure opened on `opened_day` (spec §9)."""
    return opened_day + next(days for floor, days in FIX_BANDS if severity >= floor)


def weight(criticality, severity, exploited_day, day, due):
    """An open exposure's weight on `day` (spec §11)."""
    exploited = exploited_day is not None and exploited_day <= day
    return (criticality * severity * (EXPLOITED_FACTOR if exploited else 1)
            * (OVERDUE_FACTOR if day > due else 1))


# --- reset body (spec §4) -------------------------------------------------------------

def parse_reset(body):
    """Validate a reset body. Returns it unchanged; raises `Invalid`."""
    v.obj(body, ("teams", "deployments", "feed_token", "scanner_token", "ops_token"))
    if not isinstance(body["teams"], list) or not isinstance(body["deployments"], list):
        raise v.Invalid("teams and deployments must be lists")
    tokens = [v.token(body[name], name) for name in ("feed_token", "scanner_token", "ops_token")]
    team_ids = set()
    for team in body["teams"]:
        v.obj(team, ("team_id", "token"))
        team_id = v.ident(team["team_id"], "team_id")
        if team_id in team_ids:
            raise v.Invalid(f"team {team_id} listed twice")
        team_ids.add(team_id)
        tokens.append(v.token(team["token"]))
    if len(set(tokens)) != len(tokens):
        raise v.Invalid("tokens must be unique")
    deployment_ids = set()
    for deployment in body["deployments"]:
        v.obj(deployment, ("deployment_id", "team_id", "criticality", "windows"))
        deployment_id = v.ident(deployment["deployment_id"], "deployment_id")
        if deployment_id in deployment_ids:
            raise v.Invalid(f"deployment {deployment_id} listed twice")
        deployment_ids.add(deployment_id)
        if v.ident(deployment["team_id"], "team_id") not in team_ids:
            raise v.Invalid(f"deployment {deployment_id} names an unlisted team")
        v.criticality(deployment["criticality"])
        v.windows(deployment["windows"])
    return body


def team_caller(team_id):
    """The caller name of a team."""
    return f"team:{team_id}"


def tops(packages, requires):
    """`via` for every package a deployment runs (stage 3, D32): {package: [names]} of the
    top-level packages that reach it over requirements between packages the deployment runs,
    sorted, the package itself included when it is top-level. `packages` maps package ->
    version key; `requires` maps (package, version key) -> ((dep package, range), ...)."""
    edges = {package: [dep for dep, _ in requires.get((package, ver), ()) if dep in packages]
             for package, ver in packages.items()}
    required = {dep for found in edges.values() for dep in found}
    via = {package: set() for package in packages}
    for top in packages:
        if top in required:
            continue
        seen, stack = set(), [top]
        while stack:
            package = stack.pop()
            if package not in seen:
                seen.add(package)
                via[package].add(top[1])
                stack.extend(edges[package])
    return {package: sorted(names) for package, names in via.items()}


def latest(history, day):
    """Last entry at or before a day (or a (day, sequence) moment)."""
    index = bisect.bisect_right(history, day, key=lambda entry: entry[0])
    return history[index - 1] if index else None


@dataclass(slots=True)
class Scan:
    """The two spellings of a scan, plus its lazily computed dependency paths."""
    day: int
    text: dict
    packages: dict
    via: dict | None = None


class Snapshot(NamedTuple):
    """A deployment's last scan and the opening days of its still-open exposures."""
    day: int
    scan: Scan | None
    opened: dict


class State:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """Materialize a deployment snapshot only on days its scan or exposures change.
    A late scan replaces the end of just one deployment's history. Keep references to
    superseded snapshots for reads with an earlier knowledge cutoff."""

    def __init__(self, reset):
        self.teams = {t["team_id"]: {} for t in reset["teams"]}
        self.token_caller = {reset["feed_token"]: "feed", reset["scanner_token"]: "scanner",
                             reset["ops_token"]: "ops"}
        for team in reset["teams"]:
            self.token_caller[team["token"]] = team_caller(team["team_id"])
        self.caller_token = {caller: tok for tok, caller in self.token_caller.items()}
        self.used_tokens = set(self.token_caller)       # every token ever held (spec §5)
        self.deployments = {
            d["deployment_id"]: {"team_id": d["team_id"], "criticality": d["criticality"],
                                 "windows": frozenset(d["windows"]), "packages": {},
                                 "freezes": [],
                                 "settings": [(-1, d["criticality"], frozenset(d["windows"]))],
                                 "scans": [],       # [(moment, Scan)] in effective order
                                 "history": [Snapshot(-1, None, {})],
                                 "superseded": {}}  # day -> [(arrival day, old snapshot)]
            for d in reset["deployments"]}
        self.releases = {}          # package -> ascending list of version tuples
        self.released = {}          # (package, version key) -> released spelling
        self.requires = {}          # (package, version key) -> ((dep package, range), ...)
        self.yanked = set()         # still released and scannable, excluded from plans
        self.advisories = {}        # advisory_id -> record (parsed ranges kept alongside)
        self.by_package = {}        # package -> [advisory_id]
        self.runners = {}           # package -> {deployment_id running it}
        self.revisions = []         # [(moment, advisory_id, parsed ranges)] incl. withdrawal
        self.acceptances = {}       # (deployment_id, advisory_id) -> [(from, max until)]
        self.plans = {}
        self.plan_sources = {}      # day -> [(deployment_id, package, version before plan)]
        self.sequence = 0           # acceptance order breaks ties within an effective day
        self.highest = 0
        self.floor = 0              # earliest as_of after stage 1/2 import
        self.known_floor = 0        # earliest known and scan day after earlier-stage import
        self._summaries = {}
        # The planner's read-only views (decision D10 interface), cached between plans and
        # dropped for the one deployment, advisory or package a write touches.
        self._view_deployments = {}
        self._view_advisories = {}
        self._view_releases = {}
        self._view_requires = {}    # package -> {version key: requires}, replaced on change

    # --- callers -------------------------------------------------------------------------

    def caller_of(self, tok):
        """The caller holding token `tok`, or None."""
        return self.token_caller.get(tok)

    @staticmethod
    def team_of(caller):
        """The team id of a team caller, else None."""
        return caller[5:] if caller.startswith("team:") else None

    # --- records -------------------------------------------------------------------------

    @staticmethod
    def snapshot(row, day, known=None):
        """A correction accepted while the highest day is H is visible iff known >= H.
        For older reads take the state just before the first invisible correction (D46).
        Only scans can retroactively change a deployment's snapshot."""
        if known is not None:
            changes = row["superseded"].get(day, ())
            i = bisect.bisect_right(changes, known, key=lambda change: change[0])
            if i < len(changes):
                return changes[i][1]
        return latest(row["history"], day)

    def deployment_record(self, deployment_id, as_of=None):
        """GET /deployments/{id} and the current deployment after a scan or change."""
        row = self.deployments[deployment_id]
        if as_of is None:
            criticality, windows = row["criticality"], row["windows"]
            scan = row["history"][-1].scan
        else:
            _, criticality, windows = latest(row["settings"], as_of)
            scan = self.snapshot(row, as_of).scan
        text, last_scan_day = (scan.text, scan.day) if scan else ({}, None)
        return {"deployment_id": deployment_id, "team_id": row["team_id"],
                "criticality": criticality, "windows": sorted(windows),
                "packages": [{"ecosystem": eco, "package": name, "version": version}
                             for (eco, name), version in sorted(text.items())],
                "last_scan_day": last_scan_day}

    def advisory_record(self, advisory_id):
        """GET /advisories/{id} (spec §7)."""
        row = self.advisories[advisory_id]
        ecosystem, name = row["package"]
        return {"advisory_id": advisory_id, "ecosystem": ecosystem, "package": name,
                "ranges": [dict(r) for r in row["ranges"]], "severity": row["severity"],
                "likelihood": row["likelihood"], "published_day": row["published_day"],
                "exploited_day": row["exploited_day"], "amended_day": row["amended_day"],
                "withdrawn_day": row["withdrawn_day"]}

    def accepted_until(self, key, day):
        """The running maximum through day suffices, even across gaps or reopenings."""
        periods = self.acceptances.get(key)
        if periods:
            period = latest(periods, day)
            if period and period[1] >= day:
                return period[1]
        return None

    @staticmethod
    def _risk_terms(advisory, day, known):
        """Severity and exploit status at end of day, including only flags known then."""
        severity = latest(advisory["severity_history"], day)[1]
        since = advisory["exploited_day"]
        exploited = since is not None and since <= day and (
            known is None or advisory["flagged_day"] <= known)
        return severity, exploited

    def exposure_page(self, deployment_ids, after, limit, ecosystem, as_of=None, known=None):
        """Walk in pair order, skipping whole deployments before the cursor."""
        day = self.highest if as_of is None else as_of
        page = []
        for dep in sorted(self.deployments if deployment_ids is None else deployment_ids):
            if after and dep < after[0]:
                continue
            snapshot = self.snapshot(self.deployments[dep], day, known)
            scan = snapshot.scan
            for aid in sorted(snapshot.opened):
                if after and (dep, aid) <= after:
                    continue
                advisory = self.advisories[aid]
                package = advisory["package"]
                if ecosystem is not None and package[0] != ecosystem:
                    continue
                if len(page) == limit:
                    return page, True
                if scan.via is None:
                    scan.via = tops(scan.packages, self.requires)
                opened = snapshot.opened[aid]
                severity, exploited = self._risk_terms(advisory, day, known)
                due = fix_by(opened, severity)
                until = self.accepted_until((dep, aid), day)
                page.append({"deployment_id": dep, "advisory_id": aid,
                             "ecosystem": package[0], "package": package[1],
                             "version": scan.text[package], "via": scan.via[package],
                             "opened_day": opened, "fix_by": due, "exploited": exploited,
                             "overdue": until is None and day > due, "accepted_until": until})
        return page, False

    def accepted(self, day):
        """Called only on success, after the command used the current sequence number."""
        self.sequence += 1
        self.highest = max(self.highest, day)
        self._summaries.clear()

    def summary(self, as_of=None, known=None):
        """Tally the same snapshots as the exposure pages. Compute advisory terms once."""
        day = self.highest if as_of is None else as_of
        cached = self._summaries.get((day, known))
        if cached is not None:
            return cached.copy()
        terms = {}
        for aid, advisory in self.advisories.items():
            if advisory["published_day"] <= day:
                severity, exploited = self._risk_terms(advisory, day, known)
                terms[aid] = (fix_by(0, severity), exploited,
                              severity * (EXPLOITED_FACTOR if exploited else 1))
        count = overdue = flagged = risk = 0
        for dep, row in self.deployments.items():
            criticality = latest(row["settings"], day)[1]
            opened = self.snapshot(row, day, known).opened
            count += len(opened)
            for aid, start in opened.items():
                grace, exploited, base = terms[aid]
                flagged += exploited
                if self.acceptances and self.accepted_until((dep, aid), day) is not None:
                    continue
                late = day > start + grace
                overdue += late
                risk += criticality * base * (OVERDUE_FACTOR if late else 1)
        result = {"day": day, "open_exposures": count, "overdue": overdue,
                  "exploited_open": flagged, "risk": risk}
        self._summaries[day, known] = result
        return result.copy()

    # --- exposure history --------------------------------------------------------------

    @staticmethod
    def _save(history, snapshot):
        # Only the end of a day can be queried, but every intervening moment contributes
        # to continuity, including a close and reopen on the same day.
        if history[-1].day == snapshot.day:
            history[-1] = snapshot
        else:
            history.append(snapshot)

    def _apply_scan(self, history, moment, scan):
        previous = history[-1].opened
        opened = {}
        for package, version in scan.packages.items():
            for aid in self.by_package.get(package, ()):
                changes = self.advisories[aid]["coverage"]
                revision = changes[-1] if changes[-1][0] <= moment else latest(changes, moment)
                if revision and v.inside(version, revision[1]):
                    opened[aid] = previous.get(aid, scan.day)
        self._save(history, Snapshot(scan.day, scan, opened))

    def _apply_revision(self, history, day, aid, ranges):
        last = history[-1]
        package = self.advisories[aid]["package"]
        if last.scan is None or package not in last.scan.packages:
            return
        affected = v.inside(last.scan.packages[package], ranges)
        if affected == (aid in last.opened):
            return
        opened = last.opened.copy()
        if affected:
            opened[aid] = day
        else:
            del opened[aid]
        self._save(history, Snapshot(day, last.scan, opened))

    def _revise(self, aid, day, ranges):
        advisory = self.advisories[aid]
        moment = (day, self.sequence)
        advisory["coverage"].append((moment, ranges))
        self.revisions.append((moment, aid, ranges))
        for dep in self.runners.get(advisory["package"], ()):
            self._apply_revision(self.deployments[dep]["history"], day, aid, ranges)

    def _insert_scan(self, row, scan):
        """Insert after all previous moments on its day. Replay only later events on
        this deployment, at most 14 days. A later scan can inherit a new opening day."""
        day = scan.day
        history, scans = row["history"], row["scans"]
        moment = (day, self.sequence)
        index = bisect.bisect_right(scans, moment, key=lambda item: item[0])
        scans.insert(index, (moment, scan))
        if day < self.highest:
            for past in range(day, self.highest):
                changes = row["superseded"].setdefault(past, [])
                if not changes or changes[-1][0] != self.highest:
                    changes.append((self.highest, latest(history, past)))
            del history[bisect.bisect_right(history, day, key=lambda item: item.day):]
        self._apply_scan(history, moment, scan)
        if day < self.highest:
            first = bisect.bisect_right(self.revisions, moment, key=lambda item: item[0])
            events = scans[index + 1:] + self.revisions[first:]
            for event in sorted(events, key=lambda item: item[0]):
                if len(event) == 2:
                    self._apply_scan(history, *event)
                else:
                    at, aid, ranges = event
                    self._apply_revision(history, at[0], aid, ranges)

    # --- commands --------------------------------------------------------------------------
    # Each takes a validated body and either raises Refusal or changes state and returns
    # (status, answer). The caller has already passed token, permission, path, body, key and
    # stale_time checks.

    def release(self, body):
        """POST /releases (spec §6)."""
        package = v.package_key(body)
        parsed = v.version(package[0], body["version"])
        if (package, parsed) in self.released:
            raise Refusal(409, "already_released", f"{package[1]} {body['version']} is released")
        self.released[package, parsed] = body["version"]
        bisect.insort(self.releases.setdefault(package, []), parsed)
        self._view_releases.pop(package, None)
        needs = v.requires(package[0], package[1], body.get("requires", []))
        self.requires[package, parsed] = needs
        self._view_requires[package] = {**self._view_requires.get(package, {}), parsed: needs}
        return 201, {"release": {"ecosystem": package[0], "package": package[1],
                                 "version": body["version"], "day": body["day"],
                                 "requires": [{"package": r["package"],
                                               "range": {"introduced": r["range"]["introduced"],
                                                         "fixed": r["range"]["fixed"]}}
                                              for r in body.get("requires", [])]}}

    def yank(self, body):
        """Remove a target from future plans while keeping its release for scans."""
        package = v.package_key(body)
        target = v.version(package[0], body["version"])
        identity = (package, target)
        if identity not in self.released:
            raise Refusal(409, "unknown_release", "no such release")
        if identity in self.yanked:
            raise Refusal(409, "already_yanked", "release was already yanked")
        self.yanked.add(identity)
        self._view_releases.pop(package, None)
        return 200, {"yank": {"ecosystem": package[0], "package": package[1],
                              "version": self.released[identity], "day": body["day"]}}

    def freeze(self, caller, body):
        """Schedule an inclusive freeze without changing windows or earlier plans."""
        deployment_id = body["deployment_id"]
        row = self.deployments.get(deployment_id)
        team = self.team_of(caller)
        if row is None or (team is not None and team != row["team_id"]):
            raise Refusal(404, "not_found", f"no deployment {deployment_id}")
        row["freezes"].append((body["from"], body["until"]))
        return 201, {"freeze": {"deployment_id": deployment_id, "from": body["from"],
                               "until": body["until"], "day": body["day"]}}

    def frozen(self, deployment_id, day):
        """Every scheduled interval counts, including overlapping intervals."""
        periods = self.deployments[deployment_id]["freezes"]
        return any(start <= day <= end for start, end in periods)

    def advisory(self, body):
        """POST /advisories (spec §7). Publication opens exposures on its day (spec §9)."""
        advisory_id = body["advisory_id"]
        if advisory_id in self.advisories:
            raise Refusal(409, "already_exists", f"advisory {advisory_id} exists")
        package, day = v.package_key(body), body["day"]
        self.advisories[advisory_id] = {
            "package": package,
            "ranges": [{"introduced": r["introduced"], "fixed": r["fixed"]}
                       for r in body["ranges"]],
            "parsed": v.ranges(package[0], body["ranges"]),
            "severity": body["severity"], "likelihood": body["likelihood"],
            "published_day": day, "exploited_day": None, "flagged_day": None,
            "amended_day": None, "withdrawn_day": None,
            "severity_history": [(day, body["severity"])], "coverage": []}
        self.by_package.setdefault(package, []).append(advisory_id)
        self._revise(advisory_id, day, self.advisories[advisory_id]["parsed"])
        return 201, {"advisory": self.advisory_record(advisory_id)}

    def _active(self, advisory_id):
        advisory = self.advisories[advisory_id]
        if advisory["withdrawn_day"] is not None:
            raise Refusal(409, "withdrawn", f"advisory {advisory_id} was withdrawn")
        return advisory

    def amend(self, advisory_id, body):
        """An amendment replaces just the fields supplied, even for an unchanged value."""
        advisory = self._active(advisory_id)
        day = body["day"]
        if "severity" in body:
            advisory["severity"] = body["severity"]
            advisory["severity_history"].append((day, body["severity"]))
        if "ranges" in body:
            advisory["ranges"] = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                                  for r in body["ranges"]]
            advisory["parsed"] = v.ranges(advisory["package"][0], body["ranges"])
            self._revise(advisory_id, day, advisory["parsed"])
        advisory["amended_day"] = day
        self._view_advisories.pop(advisory_id, None)
        return 200, {"advisory": self.advisory_record(advisory_id)}

    def withdraw(self, advisory_id, body):
        """Keep the advisory record readable but close its coverage permanently."""
        advisory = self._active(advisory_id)
        advisory["withdrawn_day"] = body["day"]
        self._revise(advisory_id, body["day"], ())
        self._view_advisories.pop(advisory_id, None)
        return 200, {"advisory": self.advisory_record(advisory_id)}

    def exploited(self, advisory_id, body):
        """The effective day may precede the day the feed told us."""
        advisory = self._active(advisory_id)
        if advisory["exploited_day"] is not None:
            raise Refusal(409, "already_exploited", f"advisory {advisory_id} is flagged")
        since = body.get("since", body["day"])
        if since < advisory["published_day"]:
            raise Refusal(409, "before_publication", "since is before publication")
        advisory["exploited_day"] = since
        advisory["flagged_day"] = body["day"]
        self._view_advisories.pop(advisory_id, None)
        return 200, {"advisory": self.advisory_record(advisory_id)}

    def accept_risk(self, caller, body):
        """Accept the pair through the inclusive end day, including future reopenings."""
        dep, aid = body["deployment_id"], body["advisory_id"]
        row = self.deployments.get(dep)
        team = self.team_of(caller)
        if row is None or (team is not None and team != row["team_id"]):
            raise Refusal(404, "not_found", f"no deployment {dep}")
        if aid not in row["history"][-1].opened:
            raise Refusal(409, "not_exposed", f"{dep} is not exposed to {aid}")
        periods = self.acceptances.setdefault((dep, aid), [])
        day, until = body["day"], body["until"]
        if not periods or until > periods[-1][1]:
            periods.append((day, until))
        return 201, {"acceptance": {"deployment_id": dep, "advisory_id": aid,
                                    "from": day, "until": until}}

    def scan(self, deployment_id, body):
        """POST /deployments/{id}/scans (spec §8): the list replaces what the deployment
        runs."""
        running, text = {}, {}
        for row in body["packages"]:
            package = v.package_key(row)
            parsed = v.version(package[0], row["version"])
            if (package, parsed) not in self.released:
                raise Refusal(409, "unknown_release",
                              f"{row['package']} {row['version']} is not released")
            running[package] = parsed
            text[package] = row["version"]
        deployment = self.deployments[deployment_id]
        self._insert_scan(deployment, Scan(body["day"], text, running))
        latest_packages = deployment["history"][-1].scan.packages
        if latest_packages is running:
            for package in deployment["packages"]:
                self.runners[package].discard(deployment_id)
            for package in running:
                self.runners.setdefault(package, set()).add(deployment_id)
            deployment["packages"] = running
            self._view_deployments.pop(deployment_id, None)
        return 200, {"deployment": self.deployment_record(deployment_id)}

    def change(self, deployment_id, body):
        """POST /deployments/{id}/changes (spec §8). Open exposures keep their fix-by day.
        Every change carries a day no lower than any accepted one, so the values in force
        from now on are simply the latest."""
        deployment = self.deployments[deployment_id]
        if "criticality" in body:
            deployment["criticality"] = body["criticality"]
        if "windows" in body:
            deployment["windows"] = frozenset(body["windows"])
        deployment["settings"].append((body["day"], deployment["criticality"],
                                       deployment["windows"]))
        self._view_deployments.pop(deployment_id, None)
        return 200, {"deployment": self.deployment_record(deployment_id)}

    def new_token(self, body):
        """POST /tokens (spec §5, decision D1)."""
        if "team_id" in body:
            if body["team_id"] not in self.teams:
                raise Refusal(404, "not_found", f"no team {body['team_id']}")
            caller, named = team_caller(body["team_id"]), {"team_id": body["team_id"]}
        else:
            caller, named = body["role"], {"role": body["role"]}
        if body["token"] in self.used_tokens:
            raise Refusal(409, "token_taken", "that token is or was held")
        del self.token_caller[self.caller_token[caller]]
        self.token_caller[body["token"]] = caller
        self.caller_token[caller] = body["token"]
        self.used_tokens.add(body["token"])
        return 200, {"token": {**named, "day": body["day"]}}

    def plan(self, body, forced=None):
        """POST /plans (spec §10). `forced` is a plan record replayed from the log, so that a
        replay never depends on the planner's code."""
        day, slots = body["day"], body["slots"]
        if day in self.plans:
            raise Refusal(409, "already_planned", f"day {day} has a plan")
        if forced is not None:
            chosen = []
            for upgrade in forced["plan"]["upgrades"]:
                package = v.package_key(upgrade)
                target = v.version(package[0], upgrade["version"])
                chosen.append((upgrade["deployment_id"], package, target))
        else:
            chosen = planner.make_plan(day, slots, *self.planner_inputs(day))  # D36: 7 arguments
        self.check_rule_3(day, slots, chosen)
        upgrades = [{"deployment_id": d, "ecosystem": p[0], "package": p[1],
                     "version": self.released[p, ver]} for d, p, ver in chosen]
        # D50: replay reaches this point with exactly the scans known to the original
        # planner. A later correction can change historical scans, but never this reference.
        self.plan_sources[day] = [(dep, package, self.deployments[dep]["packages"][package])
                                  for dep, package, _ in chosen]
        self.plans[day] = {"day": day, "slots": slots, "upgrades": upgrades}
        return 201, {"plan": {"day": day, "slots": slots, "upgrades": [dict(u) for u in upgrades]}}

    # --- the planner seam (decision D10) ---------------------------------------------------

    def planner_inputs(self, day):
        """Cache stable fleet data, but give each plan a fresh two-day attempt window.
        Later writes never mutate views handed to an earlier plan (D10, D50)."""
        deployments = {}
        for deployment_id, row in self.deployments.items():
            view = self._view_deployments.get(deployment_id)
            frozen = self.frozen(deployment_id, day)
            if view is None or view["frozen"] != frozen:
                scan = row["history"][-1].scan
                view = {"team_id": row["team_id"], "last_scan_day": scan.day if scan else None,
                        "criticality": row["criticality"], "windows": row["windows"],
                        "frozen": frozen, "packages": dict(row["packages"])}
                self._view_deployments[deployment_id] = view
            deployments[deployment_id] = {**view, "recent_attempts": {}}
        # Iterate oldest first so the latest plan wins independently for each package.
        for past in (day - 2, day - 1):
            for dep, package, running in self.plan_sources.get(past, ()):
                deployments[dep]["recent_attempts"][package] = (past, running)
        advisories = {}
        for advisory_id, row in self.advisories.items():
            if row["withdrawn_day"] is not None:
                continue
            view = self._view_advisories.get(advisory_id)
            if view is None:
                view = {"package": row["package"], "ranges": list(row["parsed"]),
                        "severity": row["severity"], "likelihood": row["likelihood"],
                        "published_day": row["published_day"],
                        "exploited_day": row["exploited_day"]}
                self._view_advisories[advisory_id] = view
            advisories[advisory_id] = view
        releases = {}
        for package, versions in self.releases.items():
            view = self._view_releases.get(package)
            if view is None:
                view = [ver for ver in versions if (package, ver) not in self.yanked]
                self._view_releases[package] = view
            releases[package] = view
        # D36: what every release requires, yanked ones included. Each package's dict is
        # replaced, never changed, when the package gains a release.
        requires = dict(self._view_requires)
        exposures = []
        for dep, row in self.deployments.items():
            for aid, opened in row["history"][-1].opened.items():
                advisory = advisories[aid]
                exposures.append({"deployment_id": dep, "advisory_id": aid,
                                  "package": advisory["package"], "opened_day": opened,
                                  "fix_by": fix_by(opened, advisory["severity"]),
                                  "accepted": self.accepted_until((dep, aid), day) is not None})
        return deployments, advisories, exposures, releases, requires

    def check_rule_3(self, day, slots, chosen):
        """Refuse to publish a plan that breaks rule 3 of spec §1 (a planner defect)."""
        seen, shared = set(), set()
        plain = 0
        for deployment_id, package, target in chosen:
            row = self.deployments.get(deployment_id)
            if row is None or day % 7 not in row["windows"]:
                raise RuntimeError(f"planner upgraded {deployment_id} outside its windows")
            if self.frozen(deployment_id, day):
                raise RuntimeError(f"planner upgraded frozen deployment {deployment_id}")
            if (package, target) in self.yanked:
                raise RuntimeError("planner selected a yanked target")
            running = row["packages"].get(package)
            if running is None or (package, target) not in self.released \
                    or not target > running:
                raise RuntimeError(f"planner upgrade {deployment_id} {package} {target} "
                                   "is not a released newer version it runs")
            if (deployment_id, package) in seen:
                raise RuntimeError(f"planner upgraded {deployment_id} {package} twice")
            seen.add((deployment_id, package))
            if package[0] == "plain":
                plain += 1
            else:
                shared.add((package, target))
        if plain + len(shared) > slots:
            raise RuntimeError("planner exceeded its slot budget")
        self._check_requirements(chosen)

    def _check_requirements(self, chosen):
        """Rule 3 in stage 3 (L420-L422): with a deployment's upgrades carried out together,
        every requirement of an upgraded package, and every requirement on one, holds."""
        moves = {}
        for deployment_id, package, target in chosen:
            moves.setdefault(deployment_id, {})[package] = target
        for deployment_id, moved in moves.items():
            running = {**self.deployments[deployment_id]["packages"], **moved}
            for package, ver in running.items():
                for dep, wanted in self.requires.get((package, ver), ()):
                    if (package in moved or dep in moved) and \
                            (dep not in running or not v.inside(running[dep], (wanted,))):
                        raise RuntimeError(f"planner breaks {deployment_id}: {package} "
                                           f"requires {dep} in {wanted}")

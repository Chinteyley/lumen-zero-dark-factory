"""The fleet as the service knows it, and the commands that change it (spec §4–§11).

`State` is plain in-memory data with no I/O and no locking; the service layer serialises
access, checks tokens, idempotency keys and `stale_time`, and makes changes durable.
State refusals are raised as `Refusal` and stored for retries like any other answer.
"""
from __future__ import annotations

import bisect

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


class State:  # pylint: disable=too-many-instance-attributes
    """Everything accepted since the last reset."""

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
                                 "scan_text": {}, "freezes": [],
                                 "last_scan_day": None}
            for d in reset["deployments"]}
        self.releases = {}          # package -> ascending list of version tuples
        self.released = {}          # (package, version key) -> released spelling
        self.yanked = set()         # still released and scannable, excluded from plans
        self.advisories = {}        # advisory_id -> record (parsed ranges kept alongside)
        self.by_package = {}        # package -> [advisory_id]
        self.runners = {}           # package -> {deployment_id running it}
        # (deployment_id, advisory_id) -> {deployment_id, advisory_id, package, opened_day,
        # fix_by}: exactly the planner's exposure shape. A record is never changed once made,
        # so the planner reads these dicts directly instead of copies.
        self.exposures = {}
        self.held = {d: set() for d in self.deployments}   # deployment -> {advisory_id}
        self.plans = {}             # day -> plan record
        self.highest = 0            # the highest accepted day (spec §3)
        self._order = {}            # optional ecosystem -> sorted exposure keys
        self._summary = None
        # The planner's read-only views (decision D10 interface), cached between plans and
        # dropped for the one deployment, advisory or package a write touches.
        self._view_deployments = {}
        self._view_advisories = {}
        self._view_releases = {}

    # --- callers -------------------------------------------------------------------------

    def caller_of(self, tok):
        """The caller holding token `tok`, or None."""
        return self.token_caller.get(tok)

    @staticmethod
    def team_of(caller):
        """The team id of a team caller, else None."""
        return caller[5:] if caller.startswith("team:") else None

    # --- records -------------------------------------------------------------------------

    def deployment_record(self, deployment_id):
        """GET /deployments/{id} (spec §8)."""
        row = self.deployments[deployment_id]
        return {"deployment_id": deployment_id, "team_id": row["team_id"],
                "criticality": row["criticality"], "windows": sorted(row["windows"]),
                "packages": [{"ecosystem": eco, "package": name, "version": text}
                             for (eco, name), text in sorted(row["scan_text"].items())],
                "last_scan_day": row["last_scan_day"]}

    def advisory_record(self, advisory_id):
        """GET /advisories/{id} (spec §7)."""
        row = self.advisories[advisory_id]
        ecosystem, name = row["package"]
        return {"advisory_id": advisory_id, "ecosystem": ecosystem, "package": name,
                "ranges": [dict(r) for r in row["ranges"]], "severity": row["severity"],
                "likelihood": row["likelihood"], "published_day": row["published_day"],
                "exploited_day": row["exploited_day"]}

    def exposure_record(self, key):
        """One open exposure (spec §9)."""
        deployment_id, advisory_id = key
        exposure = self.exposures[key]
        advisory = self.advisories[advisory_id]
        ecosystem, name = advisory["package"]
        running = self.deployments[deployment_id]["scan_text"][advisory["package"]]
        return {"deployment_id": deployment_id, "advisory_id": advisory_id,
                "ecosystem": ecosystem, "package": name, "version": running,
                "opened_day": exposure["opened_day"], "fix_by": exposure["fix_by"],
                "exploited": advisory["exploited_day"] is not None,
                "overdue": self.highest > exposure["fix_by"]}

    def ordered_exposures(self, ecosystem):
        """Build each filtered order once until an exposure opens or closes."""
        if None not in self._order:
            self._order[None] = sorted(self.exposures)
        if ecosystem not in self._order:
            self._order[ecosystem] = [key for key in self._order[None]
                                      if self.exposures[key]["package"][0] == ecosystem]
        return self._order[ecosystem]

    @staticmethod
    def _visible_keys(order, start, deployment_ids):
        """Jump directly to each visible deployment, even when a team has no rows."""
        if deployment_ids is None:
            for index in range(start, len(order)):
                yield order[index]
            return
        for deployment_id in sorted(deployment_ids):
            start = bisect.bisect_left(order, (deployment_id,), lo=start)
            while start < len(order) and order[start][0] == deployment_id:
                yield order[start]
                start += 1

    def exposure_page(self, deployment_ids, after, limit, ecosystem):
        """A page of open exposures limited to `deployment_ids` (None: all), after the pair
        `after` (None: from the start). Returns (records, has_more)."""
        order = self.ordered_exposures(ecosystem)
        start = 0 if after is None else bisect.bisect_right(order, after)
        page, has_more = [], False
        for key in self._visible_keys(order, start, deployment_ids):
            if len(page) == limit:
                has_more = True
                break
            page.append(self.exposure_record(key))
        return page, has_more

    def accepted(self, day):
        """After a successful command, even a same-day write can change fleet risk."""
        self.highest = day
        self._summary = None

    def summary(self):
        """GET /summary (spec §11), as of the highest accepted day."""
        if self._summary is not None:
            return self._summary.copy()
        day = self.highest
        overdue = exploited = risk = 0
        for (deployment_id, advisory_id), exposure in self.exposures.items():
            advisory = self.advisories[advisory_id]
            overdue += day > exposure["fix_by"]
            exploited += advisory["exploited_day"] is not None
            risk += weight(self.deployments[deployment_id]["criticality"], advisory["severity"],
                           advisory["exploited_day"], day, exposure["fix_by"])
        self._summary = {"day": day, "open_exposures": len(self.exposures), "overdue": overdue,
                         "exploited_open": exploited, "risk": risk}
        return self._summary.copy()

    # --- exposures (spec §1 rule 2, §9) --------------------------------------------------

    def _open(self, deployment_id, advisory_id, day):
        advisory = self.advisories[advisory_id]
        self.exposures[(deployment_id, advisory_id)] = {
            "deployment_id": deployment_id, "advisory_id": advisory_id,
            "package": advisory["package"], "opened_day": day,
            "fix_by": fix_by(day, advisory["severity"])}
        self.held[deployment_id].add(advisory_id)
        self._order.clear()

    def _close(self, deployment_id, advisory_id):
        del self.exposures[(deployment_id, advisory_id)]
        self.held[deployment_id].discard(advisory_id)
        self._order.clear()

    def _holding(self, deployment_id):
        """The advisories a deployment is exposed to by what it runs now."""
        found = set()
        for package, running in self.deployments[deployment_id]["packages"].items():
            for advisory_id in self.by_package.get(package, ()):
                if v.inside(running, self.advisories[advisory_id]["parsed"]):
                    found.add(advisory_id)
        return found

    def _refresh(self, deployment_id, day):
        """Open and close a deployment's exposures after a scan. An exposure that keeps
        holding stays the same exposure, with its opened_day and fix_by (decision D4)."""
        holding = self._holding(deployment_id)
        current = self.held[deployment_id]
        for advisory_id in sorted(current - holding):
            self._close(deployment_id, advisory_id)
        for advisory_id in sorted(holding - current):
            self._open(deployment_id, advisory_id, day)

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
        return 201, {"release": {"ecosystem": package[0], "package": package[1],
                                 "version": body["version"], "day": body["day"]}}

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
            "published_day": day, "exploited_day": None}
        self.by_package.setdefault(package, []).append(advisory_id)
        parsed = self.advisories[advisory_id]["parsed"]
        for deployment_id in sorted(self.runners.get(package, ())):
            if v.inside(self.deployments[deployment_id]["packages"][package], parsed):
                self._open(deployment_id, advisory_id, day)
        return 201, {"advisory": self.advisory_record(advisory_id)}

    def exploited(self, advisory_id, body):
        """POST /advisories/{id}/exploited (spec §7)."""
        advisory = self.advisories[advisory_id]
        if advisory["exploited_day"] is not None:
            raise Refusal(409, "already_exploited", f"advisory {advisory_id} is flagged")
        advisory["exploited_day"] = body["day"]
        self._view_advisories.pop(advisory_id, None)
        return 200, {"advisory": self.advisory_record(advisory_id)}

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
        for package in deployment["packages"]:
            self.runners[package].discard(deployment_id)
        for package in running:
            self.runners.setdefault(package, set()).add(deployment_id)
        deployment["packages"] = running
        deployment["scan_text"] = text
        deployment["last_scan_day"] = body["day"]
        self._view_deployments.pop(deployment_id, None)
        self._refresh(deployment_id, body["day"])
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
            chosen = planner.make_plan(day, slots, *self.planner_inputs(day))
        self.check_rule_3(day, slots, chosen)
        upgrades = [{"deployment_id": d, "ecosystem": p[0], "package": p[1],
                     "version": self.released[p, ver]} for d, p, ver in chosen]
        self.plans[day] = {"day": day, "slots": slots, "upgrades": upgrades}
        return 201, {"plan": {"day": day, "slots": slots, "upgrades": [dict(u) for u in upgrades]}}

    # --- the planner seam (decision D10) ---------------------------------------------------

    def planner_inputs(self, day):
        """What the planner reads, in force on the plan's day. Each view is built once and
        kept until a write touches it; the planner never mutates its inputs (D10), and every
        dict handed out here is replaced, never changed, when the state moves on."""
        deployments = {}
        for deployment_id, row in self.deployments.items():
            view = self._view_deployments.get(deployment_id)
            frozen = self.frozen(deployment_id, day)
            if view is None or view["frozen"] != frozen:
                view = {"criticality": row["criticality"], "windows": row["windows"],
                        "frozen": frozen, "packages": dict(row["packages"])}
                self._view_deployments[deployment_id] = view
            deployments[deployment_id] = view
        advisories = {}
        for advisory_id, row in self.advisories.items():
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
        return deployments, advisories, list(self.exposures.values()), releases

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

"""The service: routing, callers, the check order of spec §4, retries (§12), durability (§2)
and state transfer (§13). One lock serialises every request, so concurrent requests and
concurrent retries behave as if they arrived one at a time (spec §1).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qsl, unquote

from . import validation as v
from .versions import ECOSYSTEMS
from .state import Refusal, State, parse_reset
from .storage import Log, canonical

EXPORT_FORMAT = "exposure-export"
EXPORT_VERSION = 4
# Mark the originating stage of imported requests so their stale-time rule and stored
# answers survive restart and subsequent migrations, including mixed histories.
ERAS = ("legacy", "s2", "s3")
SCAN_LAG = 14
DASHBOARD = Path(__file__).with_name("dashboard.html")
MAX_KEY = 200                                   # spec §12: Idempotency-Key length


def error(status, code, message):
    """An error answer (spec §4)."""
    return status, {"error": {"code": code, "message": message}}


class Raw:  # pylint: disable=too-few-public-methods
    """An answer body ready for the wire."""

    def __init__(self, data, content_type="application/json"):
        self.data = data
        self.content_type = content_type


# --- the state-changing requests (spec §12, yanks and freezes) ----------------------------

def _release_body(body):
    """A release may also carry `requires` (stage 3, D30); these are body checks."""
    v.obj(body, ("package", "version", "day"), ("ecosystem", "requires"))
    ecosystem, name = v.package_key(body)
    v.version(ecosystem, body["version"])
    if "requires" in body:
        v.requires(ecosystem, name, body["requires"])
    v.day(body["day"])


def _yank_body(body):
    v.obj(body, ("package", "version", "day"), ("ecosystem",))
    ecosystem, _ = v.package_key(body)
    v.version(ecosystem, body["version"])
    v.day(body["day"])


def _freeze_body(body):
    v.obj(body, ("deployment_id", "from", "until", "day"))
    v.ident(body["deployment_id"], "deployment_id")
    start = v.integer(body["from"], "from", v.day(body["day"]))
    v.integer(body["until"], "until", start)


def _advisory_body(body):
    v.obj(body, ("advisory_id", "package", "ranges", "severity", "likelihood", "day"),
          ("ecosystem",))
    v.ident(body["advisory_id"], "advisory_id")
    ecosystem, _ = v.package_key(body)
    v.ranges(ecosystem, body["ranges"])
    v.integer(body["severity"], "severity", 0, 100)
    v.integer(body["likelihood"], "likelihood", 0, 1000)
    v.day(body["day"])


def _acceptance_body(body):
    v.obj(body, ("deployment_id", "advisory_id", "until", "day"))
    v.ident(body["deployment_id"], "deployment_id")
    v.ident(body["advisory_id"], "advisory_id")
    v.integer(body["until"], "until", v.day(body["day"]))


def _exploited_body(body):
    v.obj(body, ("day",), ("since",))
    day = v.day(body["day"])
    if "since" in body:
        v.integer(body["since"], "since", 0, day)


def _amend_body(body, ecosystem):
    v.obj(body, ("day",), ("ranges", "severity"))
    v.day(body["day"])
    if "severity" not in body and "ranges" not in body:
        raise v.Invalid("an amendment needs ranges or severity")
    if "severity" in body:
        v.integer(body["severity"], "severity", 0, 100)
    if "ranges" in body:
        v.ranges(ecosystem, body["ranges"])


def _withdraw_body(body):
    v.obj(body, ("day",))
    v.day(body["day"])


def _scan_body(body):
    v.obj(body, ("day", "packages"))
    v.day(body["day"])
    if not isinstance(body["packages"], list):
        raise v.Invalid("packages must be a list")
    seen = set()
    for row in body["packages"]:
        v.obj(row, ("package", "version"), ("ecosystem",))
        package = v.package_key(row)
        v.version(package[0], row["version"])
        if package in seen:
            raise v.Invalid(f"package {row['package']} listed twice")
        seen.add(package)


def _change_body(body):
    v.obj(body, ("day",), ("criticality", "windows"))
    v.day(body["day"])
    if "criticality" not in body and "windows" not in body:
        raise v.Invalid("a change needs criticality or windows")
    if "criticality" in body:
        v.criticality(body["criticality"])
    if "windows" in body:
        v.windows(body["windows"])


def _token_body(body):
    """Decision D1: exactly one of `role` (feed or scanner) and `team_id`."""
    v.obj(body, ("token", "day"), ("role", "team_id"))
    if ("role" in body) == ("team_id" in body):
        raise v.Invalid("name exactly one of role and team_id")
    if "role" in body and body["role"] not in ("feed", "scanner"):
        raise v.Invalid("role must be feed or scanner")
    if "team_id" in body:
        v.ident(body["team_id"], "team_id")
    v.token(body["token"])
    v.day(body["day"])


def _plan_body(body):
    v.obj(body, ("day", "slots"))
    v.day(body["day"])
    v.integer(body["slots"], "slots", 0, 1000)


# (pattern, kind, the caller allowed, what the path id names, body check)
COMMANDS = [
    (re.compile(r"/yanks"), "yank", "feed", None, _yank_body),
    (re.compile(r"/freezes"), "freeze", "team_or_ops", None, _freeze_body),
    (re.compile(r"/acceptances"), "acceptance", "team_or_ops", None, _acceptance_body),
    (re.compile(r"/advisories/([^/]+)/amendments"), "amend", "feed", "advisory", _amend_body),
    (re.compile(r"/advisories/([^/]+)/withdrawal"), "withdraw", "feed", "advisory",
     _withdraw_body),
    (re.compile(r"/releases"), "release", "feed", None, _release_body),
    (re.compile(r"/advisories"), "advisory", "feed", None, _advisory_body),
    (re.compile(r"/advisories/([^/]+)/exploited"), "exploited", "feed", "advisory",
     _exploited_body),
    (re.compile(r"/deployments/([^/]+)/scans"), "scan", "scanner", "deployment", _scan_body),
    (re.compile(r"/deployments/([^/]+)/changes"), "change", "ops", "deployment", _change_body),
    (re.compile(r"/tokens"), "token", "ops", None, _token_body),
    (re.compile(r"/plans"), "plan", "ops", None, _plan_body),
]

READS = [
    (re.compile(r"/deployments/([^/]+)"), "deployment"),
    (re.compile(r"/advisories/([^/]+)"), "advisory"),
    (re.compile(r"/exposures"), "exposures"),
    (re.compile(r"/summary"), "summary"),
]


def command_for(path):
    """(kind, allowed caller, path id kind, path id, body check) of a state-changing path."""
    for pattern, kind, allowed, names, check in COMMANDS:
        found = pattern.fullmatch(path)
        if found:
            return kind, allowed, names, (found.group(1) if found.groups() else None), check
    return None


def permitted(caller, allowed):
    """Use the same permission checks for live requests and imported requests."""
    if allowed == "team_or_ops":
        return caller == "ops" or State.team_of(caller) is not None
    return caller == allowed


def path_id_known(state, names, path_id):
    """Whether the id in a path names something that exists."""
    if names is None:
        return True
    table = state.deployments if names == "deployment" else state.advisories
    return path_id in table


def validate_body(state, path_id, check, body):
    """Only amendment bounds need the path resource for validation (before key lookup)."""
    if check is _amend_body:
        check(body, state.advisories[path_id]["package"][0])
    else:
        check(body)


class Book:
    """Everything since the last reset: the state, the stored answers of §12 and the log
    lines that rebuild both."""

    def __init__(self):
        self.state = None
        self.keys = {}      # (caller, key) -> (path, canonical body, status, answer)
        self.lines = []

    def reset(self, body):
        """Start over from a validated reset body."""
        self.state = State(body)
        self.keys = {}
        self.lines = [canonical({"t": "reset", "body": body})]
        self.replay_stage = 1

    def run(self, caller, path, body, forced=None, era=None):
        """A state-changing request past the key stage: stale_time, then the state it needs
        (spec §4). Returns (status, answer); the answer is stored for retries."""
        state = self.state
        kind, _, names, path_id, check = command_for(path)
        if not path_id_known(state, names, path_id):
            raise ValueError(f"unknown path id in {path}")
        validate_body(state, path_id, check, body)
        minimum = state.highest
        if kind == "scan" and era is None:
            minimum = max(state.known_floor, state.highest - SCAN_LAG)
        if body["day"] < minimum:
            return error(409, "stale_time", f"day {body['day']} is before day {minimum}")
        try:
            if kind == "release":
                status, answer = state.release(body)
            elif kind == "yank":
                status, answer = state.yank(body)
            elif kind == "freeze":
                status, answer = state.freeze(caller, body)
            elif kind == "advisory":
                status, answer = state.advisory(body)
            elif kind == "amend":
                status, answer = state.amend(path_id, body)
            elif kind == "withdraw":
                status, answer = state.withdraw(path_id, body)
            elif kind == "acceptance":
                status, answer = state.accept_risk(caller, body)
            elif kind == "exploited":
                status, answer = state.exploited(path_id, body)
            elif kind == "scan":
                status, answer = state.scan(path_id, body)
            elif kind == "change":
                status, answer = state.change(path_id, body)
            elif kind == "token":
                status, answer = state.new_token(body)
            else:
                status, answer = state.plan(body, forced)
        except Refusal as refusal:
            return error(refusal.status, refusal.code, refusal.message)
        state.accepted(body["day"])     # only on 200/201 (spec §3)
        return status, answer

    def remember(self, caller, key, path, body, status, answer, era=None):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        """Store an answer for retries; returns the log line that records it."""
        self.keys[(caller, key)] = (path, canonical(body), status, answer)
        record = {"t": "req", "c": caller, "k": key, "p": path, "b": body,
                  "s": status, "r": answer}
        if era is not None:
            record[era] = True
        line = canonical(record)
        self.lines.append(line)
        return line

    def replay(self, record):
        """Apply one log record; raises if it does not reproduce its recorded answer."""
        if not isinstance(record, dict):
            raise ValueError("a record must be an object")
        if record.get("t") == "reset":
            self.reset(parse_reset(record["body"]))
            return
        if record.get("t") != "req" or self.state is None:
            raise ValueError("unexpected record")
        caller, key, path, body = record["c"], record["k"], record["p"], record["b"]
        if not isinstance(caller, str) or not isinstance(key, str) or not isinstance(path, str):
            raise ValueError("malformed record")
        if caller not in self.state.caller_token or (caller, key) in self.keys:
            raise ValueError("record names an unknown caller or a used key")
        command = command_for(path)
        if not 1 <= len(key) <= MAX_KEY or command is None or not permitted(caller, command[1]):
            raise ValueError("malformed record")
        kind = command[0]
        eras = [era for era in ERAS if era in record]
        if len(eras) > 1 or any(record[era] is not True for era in eras):
            raise ValueError("malformed record")
        era = eras[0] if eras else None
        stage = ERAS.index(era) + 1 if era else EXPORT_VERSION
        if stage < self.replay_stage:
            raise ValueError("an earlier-stage record after a later stage's own")
        self.replay_stage = stage
        if stage < 4 and (kind in ("amend", "withdraw", "acceptance") or "since" in body):
            raise ValueError("stage 4 request in earlier history")
        legacy = era == "legacy"
        if legacy and (kind in ("yank", "freeze") or "ecosystem" in body or
                       any("ecosystem" in item for item in body.get("packages", []))):
            raise ValueError("stage 2 request in stage 1 history")
        if stage < 3 and "requires" in body:
            raise ValueError("stage 3 request in earlier history")
        forced = record["r"] if kind == "plan" and record["s"] == 201 else None
        if forced is not None:
            _check_forced_plan(forced, legacy)
        status, answer = self.run(caller, path, body, forced, era)
        if stage < 4:
            _earlier_reply(answer, stage)
            self.state.known_floor = self.state.highest
            if stage < 3:
                self.state.floor = self.state.highest
        elif kind == "scan" and status == 409 and answer["error"]["code"] == "stale_time":
            # Earlier stage 4 logs named the highest day. Preserve that exact refusal
            # on a retry, without relaxing validation of other recorded responses.
            old = error(409, "stale_time", f"day {body['day']} is before day {self.state.highest}")
            if record["r"] == old[1]:
                answer = old[1]
        if status != record["s"] or answer != record["r"]:
            raise ValueError(f"record of {path} does not replay to its answer")
        self.remember(caller, key, path, body, status, answer, era)


def _earlier_reply(answer, stage):
    """Restore only the retry response to its original shape. Live records stay current."""
    record = next(iter(answer.values()))
    if "advisory" in answer:
        record.pop("amended_day")
        record.pop("withdrawn_day")
    if stage < 3 and "release" in answer:
        record.pop("requires")
    if stage == 1:
        record.pop("ecosystem", None)
        for item in record.get("packages", ()) or record.get("upgrades", ()):
            item.pop("ecosystem", None)


def _check_forced_plan(forced, legacy):
    """The shape of a plan record replayed from a log or an import."""
    plan = forced.get("plan") if isinstance(forced, dict) else None
    if not isinstance(plan, dict) or not isinstance(plan.get("upgrades"), list):
        raise ValueError("malformed plan record")
    for upgrade in plan["upgrades"]:
        fields = ("deployment_id", "package", "version")
        v.obj(upgrade, fields if legacy else (*fields, "ecosystem"))
        v.ident(upgrade["deployment_id"], "deployment_id")


def digest(lines, version=EXPORT_VERSION):
    """The digest an export carries, so that an import accepts only what we produced."""
    hashed = hashlib.sha256(f"exposure-export-v{version}\n".encode("ascii"))
    for line in lines:
        hashed.update(line.encode("ascii"))
        hashed.update(b"\n")
    return hashed.hexdigest()


def parse_json(raw):
    """A request body as JSON; raises Invalid on anything else. `raw` is None when the body
    could not be read at all (decision D15)."""
    if raw is None:
        raise v.Invalid("the body could not be read")
    try:
        text = raw.decode("utf-8")
        return json.loads(text, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as failure:
        raise v.Invalid("the body is not JSON") from failure


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def _query(query, allowed):
    """Defer repeated temporal parameters to their normal place in check order (D45)."""
    params = {}
    for name, value in parse_qsl(query, keep_blank_values=True):
        if name not in allowed:
            return None
        if name in params:
            if name not in ("as_of", "known"):
                return None
            value = ""  # Invalid day, even if the values were identical.
        params[name] = value
    return params


def _query_day(state, params, name, minimum):
    """D33, D45. None when absent, False when malformed or outside the allowed range."""
    if name not in params:
        return None
    text = params[name]
    if not text or not text.isascii() or not text.isdigit():
        return False
    digits = text.lstrip("0") or "0"
    if len(digits) > len(str(state.highest)):     # also keeps int() off huge strings
        return False
    day = int(digits)
    return day if minimum <= day <= state.highest else False


def _as_of(state, params):
    return _query_day(state, params, "as_of", state.floor)


def _known(state, params, as_of):
    if as_of is None:
        return False if "known" in params else None
    return _query_day(state, params, "known", max(state.known_floor, as_of))


def _only_as_of(state, query):
    """`as_of` of a read that takes no other query parameter (D33): None, a day, or False
    when the query is not valid."""
    params = _query(query, ("as_of",))
    return False if params is None else _as_of(state, params)


class Service:
    """The whole service behind one lock."""

    def __init__(self, data_dir):
        self.lock = threading.Lock()
        self.log = Log(data_dir)
        self.book = Book()
        for record in self.log.load():
            self.book.replay(record)

    # --- entry ---------------------------------------------------------------------------

    def handle(self, method, raw_path, query, authorization, keys, raw_body):
        """Answer one request. `keys` is the list of Idempotency-Key header values.
        Returns (status, answer dict, Raw or None)."""
        path = unquote(raw_path)
        if path == "/dashboard":
            if method != "GET":
                return error(405, "method_not_allowed", "use GET")
            return 200, Raw(DASHBOARD.read_bytes(), "text/html; charset=utf-8")
        if path == "/health":
            return (200, {"status": "ok"}) if method == "GET" else \
                error(405, "method_not_allowed", "use GET")
        if path.startswith("/_test/"):
            return self._test(method, path, raw_body)
        command = command_for(path)
        read = None if command else next(((p.fullmatch(path), kind) for p, kind in READS
                                          if p.fullmatch(path)), None)
        if command is None and read is None:
            return error(404, "not_found", f"no such path {path}")
        if (command and method != "POST") or (read and method != "GET"):
            return error(405, "method_not_allowed", f"{method} is not allowed on {path}")
        body = None
        if command:
            try:
                body = parse_json(raw_body)
            except v.Invalid:
                body = v.Invalid
        with self.lock:
            caller = self._caller(authorization)
            if caller is None:
                return error(401, "unauthenticated", "missing or unknown token")
            if command:
                return self._command(caller, path, command, body, keys)
            return self._read(caller, read[1], read[0], query)

    def _caller(self, authorization):
        state = self.book.state
        if state is None or authorization is None or not authorization.startswith("Bearer "):
            return None
        return state.caller_of(authorization[len("Bearer "):])

    # --- state-changing requests ---------------------------------------------------------

    def _command(self, caller, path, command, body, keys):  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-return-statements
        state = self.book.state
        _, allowed, names, path_id, check = command
        if not permitted(caller, allowed):
            return error(403, "forbidden", "this caller may not make this call")
        if not path_id_known(state, names, path_id):
            return error(404, "not_found", f"no {names} {path_id}")
        if body is v.Invalid:
            return error(422, "validation_failed", "the body is not JSON")
        try:
            validate_body(state, path_id, check, body)
        except v.Invalid as failure:
            return error(422, "validation_failed", str(failure))
        if len(keys) != 1 or not 1 <= len(keys[0]) <= MAX_KEY:
            return error(422, "validation_failed", "an Idempotency-Key of 1 to 200 characters "
                                                   "is required")
        key = keys[0]
        stored = self.book.keys.get((caller, key))
        if stored is not None:
            if stored[0] == path and stored[1] == canonical(body):
                return stored[2], stored[3]
            return error(409, "idempotency_key_reuse", "this key was used for another request")
        status, answer = self.book.run(caller, path, body)
        line = self.book.remember(caller, key, path, body, status, answer)
        self._durable(lambda: self.log.append(line))
        return status, answer

    @staticmethod
    def _durable(write):
        """Write to the log. State is already changed in memory, so a failed write must not
        let the process answer from state the disk does not hold: stop at once."""
        try:
            write()
        except OSError as failure:
            sys.stderr.write(f"fatal: cannot write the log: {failure}\n")
            sys.stderr.flush()
            os._exit(70)

    # --- reads ---------------------------------------------------------------------------

    def _read(self, caller, kind, found, query):  # pylint: disable=too-many-return-statements
        state = self.book.state
        team = state.team_of(caller)
        if kind == "deployment":
            deployment_id = found.group(1)
            if caller != "ops" and team is None:
                return error(403, "forbidden", "this caller may not read deployments")
            row = state.deployments.get(deployment_id)
            if row is None or (team is not None and row["team_id"] != team):
                return error(404, "not_found", f"no deployment {deployment_id}")
            as_of = _only_as_of(state, query)
            if as_of is False:
                return error(422, "validation_failed", "the only query parameter is as_of, "
                                                       f"a day from {state.floor} to "
                                                       f"{state.highest}")
            return 200, {"deployment": state.deployment_record(deployment_id, as_of)}
        if kind == "advisory":
            if caller != "ops":
                return error(403, "forbidden", "only ops reads advisories")
            advisory_id = found.group(1)
            if advisory_id not in state.advisories:
                return error(404, "not_found", f"no advisory {advisory_id}")
            return 200, {"advisory": state.advisory_record(advisory_id)}
        if kind == "summary":
            if caller != "ops":
                return error(403, "forbidden", "only ops reads the summary")
            params = _query(query, ("as_of", "known"))
            if params is None:
                return error(422, "validation_failed", "unexpected or repeated query parameter")
            as_of = _as_of(state, params)
            if as_of is False:
                return error(422, "validation_failed", "invalid as_of")
            known = _known(state, params, as_of)
            if known is False:
                return error(422, "validation_failed", "invalid known")
            return 200, state.summary(as_of, known)
        if caller != "ops" and team is None:
            return error(403, "forbidden", "this caller may not read exposures")
        return self._exposures(state, team, query)

    @staticmethod
    def _exposures(state, team, query):  # pylint: disable=too-many-return-statements
        """GET /exposures (spec §9, decision D5)."""
        params = _query(query, ("deployment_id", "limit", "after", "ecosystem", "as_of", "known"))
        if params is None:
            return error(422, "validation_failed", "unexpected or repeated query parameter")
        if "deployment_id" in params:
            deployment_id = params["deployment_id"]
            row = state.deployments.get(deployment_id)
            if row is None or (team is not None and row["team_id"] != team):
                return error(404, "not_found", f"no deployment {deployment_id}")
            scope = {deployment_id}
        elif team is not None:
            scope = {d for d, row in state.deployments.items() if row["team_id"] == team}
        else:
            scope = None
        ecosystem = params.get("ecosystem")
        if ecosystem is not None and ecosystem not in ECOSYSTEMS:
            return error(422, "validation_failed", "invalid ecosystem")
        limit = 100
        if "limit" in params:
            text = params["limit"]
            if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= 500:
                return error(422, "validation_failed", "limit must be 1 to 500")
            limit = int(text)
        after = None
        if "after" in params:
            parts = params["after"].split("/")
            if len(parts) != 2 or not all(v.is_ident(p) for p in parts):
                return error(422, "validation_failed", "after must be <deployment_id>/"
                                                       "<advisory_id>")
            after = tuple(parts)
        as_of = _as_of(state, params)       # D33: after deployment_id, ecosystem, limit, after
        if as_of is False:
            return error(422, "validation_failed", "as_of must be a day from "
                                                   f"{state.floor} to {state.highest}")
        known = _known(state, params, as_of)
        if known is False:
            return error(422, "validation_failed", "invalid known")
        page, has_more = state.exposure_page(scope, after, limit, ecosystem, as_of, known)
        return 200, {"exposures": page, "has_more": has_more}

    # --- /_test/ (spec §4, §13) ----------------------------------------------------------

    def _test(self, method, path, raw_body):
        if path == "/_test/export":
            if method != "GET":
                return error(405, "method_not_allowed", "use GET")
            with self.lock:
                return 200, Raw(self._export())
        if path not in ("/_test/reset", "/_test/import"):
            return error(404, "not_found", f"no such path {path}")
        if method != "POST":
            return error(405, "method_not_allowed", "use POST")
        try:
            body = parse_json(raw_body)
        except v.Invalid as failure:
            return error(422, "validation_failed", str(failure))
        if path == "/_test/reset":
            try:
                parse_reset(body)
            except v.Invalid as failure:
                return error(422, "validation_failed", str(failure))
            book = Book()
            book.reset(body)
        else:
            book = self._imported(body)
            if book is None:
                return error(422, "validation_failed", "not an export of this service")
        with self.lock:
            self._durable(lambda: self.log.rewrite(book.lines))
            self.book = book
        return 204, None

    def _export(self):
        lines = self.book.lines
        return (f'{{"digest":"{digest(lines)}","format":"{EXPORT_FORMAT}","records":['
                + ",".join(lines) + f'],"version":{EXPORT_VERSION}}}').encode("ascii")

    @staticmethod
    def _imported(document):
        """The book an export rebuilds, or None when the document is not one of ours."""
        try:
            v.obj(document, ("digest", "format", "records", "version"))
            version, records = document["version"], document["records"]
            if (document["format"] != EXPORT_FORMAT or type(version) is not int
                    or version not in (1, 2, 3, EXPORT_VERSION) or not isinstance(records, list)):
                return None
            if document["digest"] != digest(map(canonical, records), version):
                return None
            book = Book()
            for index, record in enumerate(records):
                if (record["t"] == "reset") != (index == 0):
                    return None
                if version < EXPORT_VERSION and record["t"] == "req":
                    # Earlier exports marked records they had themselves imported.
                    # Their own requests were unmarked and gain their era now.
                    if any(marker in record for marker in ERAS[version - 1:]):
                        return None
                    if not any(marker in record for marker in ERAS):
                        record = {**record, ERAS[version - 1]: True}
                book.replay(record)
                if book.lines[-1] != canonical(record):
                    return None
            return book
        except (v.Invalid, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            return None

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
from urllib.parse import parse_qsl, unquote

from . import validation as v
from .versions import ECOSYSTEMS
from .state import Refusal, State, parse_reset
from .storage import Log, canonical

EXPORT_FORMAT = "exposure-export"
EXPORT_VERSION = 1
EXPORT_SALT = b"exposure-export-v1\n"
MAX_KEY = 200                                   # spec §12: Idempotency-Key length


def error(status, code, message):
    """An error answer (spec §4)."""
    return status, {"error": {"code": code, "message": message}}


class Raw:  # pylint: disable=too-few-public-methods
    """An answer body already encoded as JSON."""

    def __init__(self, data):
        self.data = data


# --- the state-changing requests (spec §12 lists all seven) ----------------------------

def _release_body(body):
    v.obj(body, ("package", "version", "day"), ("ecosystem",))
    ecosystem, _ = v.package_key(body)
    v.version(ecosystem, body["version"])
    v.day(body["day"])


def _advisory_body(body):
    v.obj(body, ("advisory_id", "package", "ranges", "severity", "likelihood", "day"),
          ("ecosystem",))
    v.ident(body["advisory_id"], "advisory_id")
    ecosystem, _ = v.package_key(body)
    v.ranges(ecosystem, body["ranges"])
    v.integer(body["severity"], "severity", 0, 100)
    v.integer(body["likelihood"], "likelihood", 0, 1000)
    v.day(body["day"])


def _exploited_body(body):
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


def path_id_known(state, names, path_id):
    """Whether the id in a path names something that exists."""
    if names is None:
        return True
    table = state.deployments if names == "deployment" else state.advisories
    return path_id in table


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

    def run(self, caller, path, body, forced=None):
        """A state-changing request past the key stage: stale_time, then the state it needs
        (spec §4). Returns (status, answer); the answer is stored for retries."""
        state = self.state
        kind, _, names, path_id, check = command_for(path)
        if not path_id_known(state, names, path_id):
            raise ValueError(f"unknown path id in {path}")
        check(body)
        if body["day"] < state.highest:
            return error(409, "stale_time", f"day {body['day']} is before day {state.highest}")
        try:
            if kind == "release":
                status, answer = state.release(body)
            elif kind == "advisory":
                status, answer = state.advisory(body)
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
        state.highest = max(state.highest, body["day"])     # only on 200/201 (spec §3)
        return status, answer

    def remember(self, caller, key, path, body, status, answer):
        """Store an answer for retries; returns the log line that records it."""
        self.keys[(caller, key)] = (path, canonical(body), status, answer)
        line = canonical({"t": "req", "c": caller, "k": key, "p": path, "b": body,
                          "s": status, "r": answer})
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
        if not 1 <= len(key) <= MAX_KEY or command_for(path) is None:
            raise ValueError("malformed record")
        kind = command_for(path)[0]
        forced = record["r"] if kind == "plan" and record["s"] == 201 else None
        if forced is not None:
            _check_forced_plan(forced)
        status, answer = self.run(caller, path, body, forced)
        if status != record["s"] or answer != record["r"]:
            raise ValueError(f"record of {path} does not replay to its answer")
        self.remember(caller, key, path, body, status, answer)


def _check_forced_plan(forced):
    """The shape of a plan record replayed from a log or an import."""
    plan = forced.get("plan") if isinstance(forced, dict) else None
    if not isinstance(plan, dict) or not isinstance(plan.get("upgrades"), list):
        raise ValueError("malformed plan record")
    for upgrade in plan["upgrades"]:
        v.obj(upgrade, ("deployment_id", "ecosystem", "package", "version"))
        v.ident(upgrade["deployment_id"], "deployment_id")


def digest(lines):
    """The digest an export carries, so that an import accepts only what we produced."""
    hashed = hashlib.sha256(EXPORT_SALT)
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
        if caller != allowed:
            return error(403, "forbidden", "this caller may not make this call")
        if not path_id_known(state, names, path_id):
            return error(404, "not_found", f"no {names} {path_id}")
        if body is v.Invalid:
            return error(422, "validation_failed", "the body is not JSON")
        try:
            check(body)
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
            return 200, {"deployment": state.deployment_record(deployment_id)}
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
            return 200, state.summary()
        if caller != "ops" and team is None:
            return error(403, "forbidden", "this caller may not read exposures")
        return self._exposures(state, team, query)

    @staticmethod
    def _exposures(state, team, query):  # pylint: disable=too-many-return-statements
        """GET /exposures (spec §9, decision D5)."""
        params = {}
        for name, value in parse_qsl(query, keep_blank_values=True):
            if name not in ("deployment_id", "limit", "after", "ecosystem") or name in params:
                return error(422, "validation_failed", f"unexpected query parameter {name}")
            params[name] = value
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
        page, has_more = state.exposure_page(scope, after, limit, ecosystem)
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
            if document["format"] != EXPORT_FORMAT or document["version"] != EXPORT_VERSION \
                    or not isinstance(document["records"], list):
                return None
            lines = [canonical(record) for record in document["records"]]
            if document["digest"] != digest(lines):
                return None
            book = Book()
            for record in document["records"]:
                book.replay(record)
            if book.lines != lines:
                return None
            return book
        except (v.Invalid, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            return None

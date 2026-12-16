"""Check Stage 4 rules 3 and 4 on generated quarters or random plain packages.

    python tools/check_plan_rules.py --model --quarters 20 --seed 301 --jobs 4

The --quarters path uses world_4.World.play, including the oracle's conflict,
closing-set, slot, freeze and yank checks on every day. It audits current
reads at the end. The HTTP measurement tool also audits historical reads.
Without --quarters, the original independent plain-package check follows.

It drives the service only through the spec's API, building random states: deployments with random
windows and criticality, releases published in random version order, advisories with several
ranges (null bounds included), scans, changes of windows and criticality, and exploit flags. It
asks for a plan on each day with random `slots`. Each plan is checked against the state the checker
told the service, computed here independently:

  rule 3   every upgrade is on a deployment whose windows hold the plan's day, for a package it
           runs, to a released version newer than the one it runs; at most `slots` upgrades; at
           most one per deployment and package
  rule 4   when a plan has fewer than `slots` upgrades, no open exposure on a windowed deployment,
           on a deployment+package the plan does not upgrade, has a released newer version outside
           its advisory's ranges
  also     the plan echoes its day and slots; a repeat with the same key returns the same answer;
           a second plan for the day is 409 already_planned; GET /exposures lists exactly the
           exposures the checker expects (spec §9) before each plan

    # against a running service (reset is called, so never point it at real data):
    python stage-4/tools/check_plan_rules.py --url http://127.0.0.1:8080 --trials 20

    # against the in-process model with the planner in this checkout:
    python stage-4/tools/check_plan_rules.py --model --trials 20

Exit status 0 when every plan holds, 1 at the first violation (printed with the state it needs).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path


class Violation(Exception):
    """A plan or a listing broke a rule."""


# --- versions and ranges (spec §3), independent of the service and the planner ----------------

def vt(text: str) -> tuple:
    return tuple(int(x) for x in text.split("."))


def vs(t: tuple) -> str:
    return ".".join(str(x) for x in t)


def inside(version: tuple, ranges: list) -> bool:
    return any((r["introduced"] is None or version >= vt(r["introduced"])) and
               (r["fixed"] is None or version < vt(r["fixed"])) for r in ranges)


# --- services ----------------------------------------------------------------------------------

class Http:
    """A service over HTTP, standard library only."""

    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def _call(self, method, path, token=None, body=None, key=None, timeout=10.0):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        if key:
            req.add_header("Idempotency-Key", key)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as err:
            raw, status = err.read(), err.code
        return status, (json.loads(raw) if raw else None)

    def reset(self, body):
        status, answer = self._call("POST", "/_test/reset", body=body)
        if status != 204:
            raise Violation(f"reset answered {status}: {answer}")

    def post(self, path, token, body, key):
        return self._call("POST", path, token, body, key, timeout=1.0)

    def get(self, path, token, **params):
        query = "&".join(f"{k}={urllib.request.quote(str(v), safe='')}" for k, v in params.items())
        status, answer = self._call("GET", path + (f"?{query}" if query else ""), token,
                                    timeout=1.0)
        if status != 200:
            raise Violation(f"GET {path} answered {status}: {answer}")
        return answer


class ModelService:
    """tools/model_loss.Model with idempotent plan repeats and already_planned, for --model."""

    def __init__(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import model_loss  # pylint: disable=import-outside-toplevel
        self.model = model_loss.Model(os.environ.get("PLANNER_POLICY", "improved"))
        self.seen: dict = {}
        self.planned: set = set()

    def reset(self, body):
        self.seen.clear()
        self.planned.clear()
        self.model.reset(body)

    def post(self, path, token, body, key):
        if key in self.seen:
            return self.seen[key]
        if path == "/plans" and body["day"] in self.planned:
            answer = (409, {"error": {"code": "already_planned", "message": "planned"}})
        else:
            answer = self.model.post(path, token, body, key)
            if path == "/plans":
                self.planned.add(body["day"])
        self.seen[key] = answer
        return answer

    def get(self, path, token, **params):
        return self.model.get(path, token, **params)


# --- the checker ---------------------------------------------------------------------------

class Checker:  # pylint: disable=too-many-instance-attributes
    """One random trial: a fresh reset, then `days` days of random events, each ending in a plan
    that is checked."""

    def __init__(self, service, rng: random.Random, days: int):
        self.service, self.rng, self.days = service, rng, days
        self.sequence = 0
        self.plans = 0
        self.short_plans = 0

    # -- requests -------------------------------------------------------------------------------
    def send(self, path, token, body, *expected):
        self.sequence += 1
        key = f"chk-{self.sequence}"
        status, answer = self.service.post(path, token, body, key)
        if status not in expected:
            raise Violation(f"POST {path} {json.dumps(body)} answered {status}: {answer}")
        return status, answer, key

    # -- setup ------------------------------------------------------------------------------
    def reset(self):
        rng = self.rng
        tok = lambda: f"{rng.getrandbits(96):024x}"  # noqa: E731
        teams = [f"t{i}" for i in range(rng.randint(1, 3))]
        self.deployments = {}
        for i in range(rng.randint(1, 12)):
            self.deployments[f"d{i:02}"] = {
                "team_id": rng.choice(teams), "criticality": rng.randint(1, 5),
                "windows": sorted(rng.sample(range(7), rng.randint(1, 7))), "packages": {}}
        self.feed, self.scanner, self.ops = tok(), tok(), tok()
        self.service.reset({
            "teams": [{"team_id": t, "token": tok()} for t in teams],
            "deployments": [{"deployment_id": d, "team_id": x["team_id"],
                             "criticality": x["criticality"], "windows": x["windows"]}
                            for d, x in self.deployments.items()],
            "feed_token": self.feed, "scanner_token": self.scanner, "ops_token": self.ops})
        self.packages = [f"pk{i}" for i in range(rng.randint(1, 5))]
        # each package's possible versions; published in random order over the trial
        self.universe = {p: sorted({(rng.randint(0, 3), rng.randint(0, 12), rng.randint(0, 12))
                                    for _ in range(rng.randint(2, 14))}) for p in self.packages}
        self.released = {p: set() for p in self.packages}
        self.advisories: dict = {}
        self.exploited: set = set()

    # -- random events ----------------------------------------------------------------------
    def random_range(self, package):
        versions = self.universe[package]
        kind = self.rng.random()
        a, b = sorted(self.rng.sample(range(len(versions)), 2)) if len(versions) > 1 else (0, 0)
        introduced = None if kind < 0.15 else vs(versions[a])
        fixed = None if 0.15 <= kind < 0.3 or a == b else vs(versions[b])
        if introduced is not None and fixed is not None and vt(introduced) >= vt(fixed):
            fixed = None
        return {"introduced": introduced, "fixed": fixed}

    def events(self, day):  # pylint: disable=too-many-branches
        rng = self.rng
        for package in self.packages:
            unreleased = [v for v in self.universe[package] if v not in self.released[package]]
            for v in rng.sample(unreleased, min(len(unreleased), rng.choice((0, 0, 1, 2, 4)))):
                self.send("/releases", self.feed, {"package": package, "version": vs(v),
                                                   "day": day}, 201)
                self.released[package].add(v)
        for _ in range(rng.choice((0, 0, 1, 2))):
            package = rng.choice(self.packages)
            aid = f"ADV-{len(self.advisories):03}"
            ranges = [self.random_range(package) for _ in range(rng.randint(1, 3))]
            severity = rng.choice((rng.randint(0, 100), 95, 75, 50, 10))
            self.send("/advisories", self.feed, {
                "advisory_id": aid, "package": package, "ranges": ranges, "severity": severity,
                "likelihood": rng.randint(0, 1000), "day": day}, 201)
            self.advisories[aid] = {"package": package, "ranges": ranges}
        for aid in self.advisories:
            if aid not in self.exploited and rng.random() < 0.05:
                self.send(f"/advisories/{aid}/exploited", self.feed, {"day": day}, 200)
                self.exploited.add(aid)
        for did, dep in self.deployments.items():
            if rng.random() < 0.05:
                change = {"day": day}
                if rng.random() < 0.6:
                    change["criticality"] = dep["criticality"] = rng.randint(1, 5)
                if "criticality" not in change or rng.random() < 0.5:
                    change["windows"] = dep["windows"] = \
                        sorted(rng.sample(range(7), rng.randint(1, 7)))
                self.send(f"/deployments/{did}/changes", self.ops, change, 200)
            if rng.random() < 0.35:
                running = {}
                for package in self.packages:
                    if self.released[package] and rng.random() < 0.6:
                        running[package] = rng.choice(sorted(self.released[package]))
                body = {"day": day, "packages": [{"package": p, "version": vs(v)}
                                                 for p, v in sorted(running.items())]}
                self.send(f"/deployments/{did}/scans", self.scanner, body, 200)
                dep["packages"] = running

    # -- expectations -----------------------------------------------------------------------
    def expected_open(self):
        """(deployment_id, advisory_id) -> package of every exposure that holds (rule 2)."""
        out = {}
        for did, dep in self.deployments.items():
            for aid, a in self.advisories.items():
                running = dep["packages"].get(a["package"])
                if running is not None and inside(running, a["ranges"]):
                    out[(did, aid)] = a["package"]
        return out

    def listed(self):
        rows, after = [], None
        while True:
            params = {"limit": self.rng.choice((1, 3, 50, 500))}
            if after:
                params["after"] = after
            page = self.service.get("/exposures", self.ops, **params)
            rows += page["exposures"]
            if not page["has_more"]:
                return rows
            after = f"{rows[-1]['deployment_id']}/{rows[-1]['advisory_id']}"

    def check_plan(self, day):  # pylint: disable=too-many-locals,too-many-branches
        expected = self.expected_open()
        listed = self.listed()
        keys = [(r["deployment_id"], r["advisory_id"]) for r in listed]
        if keys != sorted(expected):
            raise Violation(f"day {day}: GET /exposures lists {keys}, expected "
                            f"{sorted(expected)}")
        slots = self.rng.choice((0, 1, 1, 2, 3, 5, 8, 1000))
        status, answer, key = self.send("/plans", self.ops, {"day": day, "slots": slots}, 201)
        plan = answer.get("plan") if isinstance(answer, dict) else None
        if not isinstance(plan, dict) or plan.get("day") != day or plan.get("slots") != slots \
                or not isinstance(plan.get("upgrades"), list):
            raise Violation(f"day {day}: plan does not echo day and slots: {answer}")
        state = self.describe(day, slots)
        upgrades, done = plan["upgrades"], set()
        if len(upgrades) > slots:
            raise Violation(f"rule 3: {len(upgrades)} upgrades for {slots} slots; {state}")
        for u in upgrades:
            did, package, version = u.get("deployment_id"), u.get("package"), u.get("version")
            dep = self.deployments.get(did)
            if dep is None:
                raise Violation(f"rule 3: unknown deployment in {u}; {state}")
            if day % 7 not in dep["windows"]:
                raise Violation(f"rule 3: {u} outside windows {dep['windows']}; {state}")
            if u.get("ecosystem") != "plain" or package not in dep["packages"]:
                raise Violation(f"rule 3: {did} does not run {package}: {u}; {state}")
            if not isinstance(version, str) or vt(version) not in self.released[package] or \
                    vt(version) <= dep["packages"][package]:
                raise Violation(f"rule 3: {u} is not a released version newer than "
                                f"{vs(dep['packages'][package])}; {state}")
            if (did, package) in done:
                raise Violation(f"rule 3: {did} {package} upgraded twice; {state}")
            done.add((did, package))
        if len(upgrades) < slots:
            self.short_plans += 1
            for (did, aid), package in sorted(expected.items()):
                dep = self.deployments[did]
                if day % 7 not in dep["windows"] or (did, package) in done:
                    continue
                running = dep["packages"][package]
                closers = [v for v in sorted(self.released[package])
                           if v > running and not inside(v, self.advisories[aid]["ranges"])]
                if closers:
                    raise Violation(f"rule 4: {len(upgrades)} of {slots} slots used while "
                                    f"{did} {package} -> {vs(closers[0])} would close {aid}; "
                                    f"{state}")
        again = self.service.post("/plans", self.ops, {"day": day, "slots": slots}, key)
        if again != (status, answer):
            raise Violation(f"day {day}: plan repeated with its key answered {again}, first "
                            f"{(status, answer)}")
        self.send("/plans", self.ops, {"day": day, "slots": slots}, 409)
        self.plans += 1

    def describe(self, day, slots):
        return json.dumps({"day": day, "slots": slots,
                           "deployments": {d: {"windows": x["windows"],
                                               "packages": {p: vs(v) for p, v in
                                                            x["packages"].items()}}
                                           for d, x in self.deployments.items()},
                           "released": {p: [vs(v) for v in sorted(r)]
                                        for p, r in self.released.items()},
                           "advisories": self.advisories})

    def run(self):
        self.reset()
        day = 0
        for _ in range(self.days):
            self.events(day)
            self.check_plan(day)
            day += self.rng.choice((1, 1, 1, 2, 3))


def quarter_check(job):
    profile, seed, size, sim = job
    sys.path.insert(0, sim)
    import model_loss
    import world_2
    import world_4

    sizes = world_4.largest(profile) if size == "largest" else {}
    quarter = world_4.make_quarter(seed, profile=profile, **sizes)
    losses, slowest, plans = [], 0, 0
    for policy in ("starting", "improved"):
        model = model_loss.Model(policy)
        world = world_4.World(quarter, model)
        world.play()
        world_2.audit(world)
        losses.append(world.result.loss)
        slowest = max(slowest, model.slowest)
        plans += world.day
    return profile, seed, *losses, slowest, plans


def check_quarters(args):
    from concurrent.futures import ProcessPoolExecutor
    from statistics import mean
    import model_loss

    profiles = ("standard", "shared", "staggered", "interrupted")
    jobs = [(p, seed, args.size, args.sim or str(model_loss.DEFAULT_SIM))
            for p in profiles for seed in range(args.seed, args.seed + args.quarters)]
    print("profile seed starting improved change slowest", flush=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        results = []
        for row in pool.map(quarter_check, jobs):
            results.append(row)
            profile, seed, reference, improved, elapsed, _ = row
            print(profile, seed, reference, improved, f"{100*(improved/reference-1):+.2f}%",
                  f"{elapsed*1000:.1f}ms", flush=True)
    for profile in profiles:
        rows = [r for r in results if r[0] == profile]
        ref, new = (mean(r[i] for r in rows) for i in (2, 3))
        print(f"{profile} mean {ref:.1f} {new:.1f} {100*(new/ref-1):+.2f}%")
    print(f"ok: {len(jobs)*2} quarters, {sum(r[5] for r in results)} plans checked "
          f"against Stage 4 rules 3 and 4, slowest {max(r[4] for r in results)*1000:.1f} ms")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--url", help="base URL of a running service (it will be reset)")
    target.add_argument("--model", action="store_true", help="the in-process model")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--days", type=int, default=25)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--quarters", type=int, help="world_4 seeds per profile for both policies")
    parser.add_argument("--size", choices=("sample", "largest"), default="sample")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--sim", help="directory containing world_4.py")
    args = parser.parse_args()
    if args.quarters is not None:
        if not args.model or args.quarters < 1:
            parser.error("--quarters requires --model and a positive count")
        return check_quarters(args)
    service = ModelService() if args.model else Http(args.url)
    plans = short = 0
    for trial in range(args.trials):
        checker = Checker(service, random.Random(f"{args.seed}:{trial}"), args.days)
        try:
            checker.run()
        except Violation as error:
            print(f"VIOLATION in trial {trial} (seed {args.seed}): {error}")
            return 1
        plans += checker.plans
        short += checker.short_plans
    print(f"ok: {args.trials} trials, {plans} plans checked against rules 3 and 4 "
          f"({short} plans under slots checked for the rule-4 fill)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""An in-process model of the service, for fast planner experiments only.

It answers exactly the requests world_3.World.play makes, with the same semantics as the spec, and
plans with app/planner.py. It does no validation, authentication or persistence: it is not the
service and is never shipped. tools/measure_loss.py measures the real containers; this model only
lets a policy be tried on many seeds in seconds.

    python stage-3/tools/model_loss.py --seeds 1-20 --policies starting,improved
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

STAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STAGE))
DEFAULT_SIM = Path("/Users/Shared/dark-factory/starfield-buildathon-2026/challenges/exposure/test")

from app import planner  # noqa: E402  pylint: disable=wrong-import-position

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))     # spec §9


def pkey(body):
    return body.get("ecosystem", "plain"), body["package"]


def named(package):
    return {"ecosystem": package[0], "package": package[1]}


def vt(package, text):
    if text is None:
        return None
    if package[0] == "plain":
        return tuple(int(x) for x in text.split("."))
    import world_2
    return world_2.order(package[0], text)


class Model:  # pylint: disable=too-many-instance-attributes
    """Service state as the spec defines it, for well-formed requests."""

    def __init__(self, policy):
        self.policy = policy
        self.calls = 0
        self.slowest = 0.0
        self.plan_seconds = 0.0

    def close(self):
        pass

    def reset(self, body):
        self.deps = {d["deployment_id"]: {"team_id": d["team_id"],
                                          "criticality": d["criticality"],
                                          "windows": sorted(d["windows"]), "packages": {},
                                          "last_scan_day": None}
                     for d in body["deployments"]}
        self.releases = {}
        self.requires = {}
        self.spelling = {}
        self.scans = {}
        self.freezes = {}
        self.original = {}
        self.advs: dict[str, dict] = {}
        self.by_package: dict[tuple, list] = {}
        self.open: dict[str, dict] = {d: {} for d in self.deps}
        self.day = 0

    # -- exposures --------------------------------------------------------------------------
    def refresh(self, did, day):
        dep, held = self.deps[did], self.open[did]
        now = {}
        for package, running in dep["packages"].items():
            for aid in self.by_package.get(package, ()):
                if planner.inside(running, self.advs[aid]["ranges"]):
                    now[aid] = package
        for aid in [a for a in held if a not in now]:
            del held[aid]
        for aid, package in now.items():
            if aid not in held:
                sev = self.advs[aid]["severity"]
                held[aid] = {"package": package, "opened_day": day,
                             "fix_by": day + next(n for f, n in BANDS if sev >= f)}

    # -- requests ---------------------------------------------------------------------------
    def post(self, path, token, body, key):  # pylint: disable=unused-argument,too-many-locals
        self.calls += 1
        day = body["day"]
        self.day = max(self.day, day)
        parts = path.strip("/").split("/")
        if parts == ["releases"]:
            p = pkey(body)
            key = vt(p, body["version"])
            self.requires.setdefault(p, {})[key] = tuple(
                ((p[0], r["package"]), (vt(p, r["range"]["introduced"]),
                                        vt(p, r["range"]["fixed"])))
                for r in body.get("requires", ()))
            self.spelling[p, key] = body["version"]
            lst = self.releases.setdefault(p, [])
            lst.append(key)
            lst.sort()
            return 201, {"release": body}
        if parts == ["yanks"]:
            p = pkey(body)
            self.releases[p].remove(vt(p, body["version"]))
            return 200, {"yank": body}
        if parts == ["freezes"]:
            self.freezes.setdefault(body["deployment_id"], []).append((body["from"], body["until"]))
            return 201, {"freeze": body}
        if parts == ["advisories"]:
            p = pkey(body)
            self.original[body["advisory_id"]] = body["ranges"]
            aid = body["advisory_id"]
            self.advs[aid] = {"package": p,
                              "ranges": [(vt(p, r["introduced"]),
                                          vt(p, r["fixed"]))
                                         for r in body["ranges"]],
                              "severity": body["severity"], "likelihood": body["likelihood"],
                              "published_day": day, "exploited_day": None}
            self.by_package.setdefault(p, []).append(aid)
            for did, dep in self.deps.items():
                if p in dep["packages"]:
                    self.refresh(did, day)
            return 201, {"advisory": {}}
        if parts[0] == "advisories" and parts[2] == "exploited":
            self.advs[parts[1]]["exploited_day"] = day
            return 200, {"advisory": {}}
        if parts[0] == "deployments" and parts[2] == "scans":
            dep = self.deps[parts[1]]
            scan = self.scans[parts[1]] = {pkey(p): p["version"] for p in body["packages"]}
            dep["packages"] = {p: vt(p, v) for p, v in scan.items()}
            dep["last_scan_day"] = day
            self.refresh(parts[1], day)
            return 200, {"deployment": {}}
        if parts[0] == "deployments" and parts[2] == "changes":
            dep = self.deps[parts[1]]
            if "criticality" in body:
                dep["criticality"] = body["criticality"]
            if "windows" in body:
                dep["windows"] = sorted(body["windows"])
            return 200, {"deployment": {}}
        if parts == ["tokens"]:
            return 200, {"token": {}}
        if parts == ["plans"]:
            return 201, {"plan": {"day": day, "slots": body["slots"],
                                  "upgrades": self.plan(day, body["slots"])}}
        raise AssertionError(path)

    def plan(self, day, slots):
        deployments = {did: {"criticality": d["criticality"], "windows": frozenset(d["windows"]),
                             "frozen": any(lo <= day <= hi for lo, hi in self.freezes.get(did, ())),
                             "packages": dict(d["packages"])} for did, d in self.deps.items()}
        exposures = [{"deployment_id": did, "advisory_id": aid, **e}
                     for did, held in sorted(self.open.items())
                     for aid, e in sorted(held.items())]
        started = time.perf_counter()
        os.environ["PLANNER_POLICY"] = self.policy
        upgrades = planner.make_plan(day, slots, deployments, self.advs, exposures,
                                     self.releases, self.requires)
        took = time.perf_counter() - started
        self.plan_seconds += took
        self.slowest = max(self.slowest, took)
        return [{"deployment_id": d, **named(p), "version": self.spelling[p, v]}
                for d, p, v in upgrades]

    def via(self, did):
        running = self.deps[did]["packages"]
        edges = {p: {dep for dep, _ in self.requires.get(p, {}).get(v, ()) if dep in running}
                 for p, v in running.items()}
        out = {p: [] for p in running}
        for root in sorted(set(running).difference(*edges.values())):
            stack, seen = [root], set()
            while stack:
                p = stack.pop()
                if p not in seen:
                    seen.add(p)
                    out[p].append(root[1])
                    stack.extend(edges[p])
        return out

    def get(self, path, token, **params):  # pylint: disable=unused-argument
        self.calls += 1
        parts = path.strip("/").split("/")
        if parts == ["exposures"]:
            rows = []
            for did in sorted(self.open):
                if not self.open[did]:
                    continue
                via = self.via(did)
                for aid in sorted(self.open[did]):
                    e = self.open[did][aid]
                    a = self.advs[aid]
                    rows.append({"deployment_id": did, "advisory_id": aid,
                                 **named(e["package"]), "via": via[e["package"]],
                                 "version": self.scans[did][e["package"]],
                                 "opened_day": e["opened_day"], "fix_by": e["fix_by"],
                                 "exploited": a["exploited_day"] is not None,
                                 "overdue": self.day > e["fix_by"]})
            return {"exposures": rows, "has_more": False}
        if parts[0] == "deployments":
            d = self.deps[parts[1]]
            return {"deployment": {"deployment_id": parts[1], "team_id": d["team_id"],
                                   "criticality": d["criticality"], "windows": d["windows"],
                                   "packages": [{**named(p), "version": self.scans[parts[1]][p]}
                                                for p in sorted(d["packages"])],
                                   "last_scan_day": d["last_scan_day"]}}
        if parts == ["summary"]:
            rows = self.get("/exposures", token)["exposures"]
            risk = 0
            for r in rows:
                a = self.advs[r["advisory_id"]]
                risk += planner.weight(self.deps[r["deployment_id"]]["criticality"],
                                       a["severity"], a["exploited_day"], r["fix_by"], self.day)
            return {"day": self.day, "open_exposures": len(rows),
                    "overdue": sum(r["overdue"] for r in rows),
                    "exploited_open": sum(r["exploited"] for r in rows), "risk": risk}
        if parts[0] == "advisories":
            a = self.advs[parts[1]]
            return {"advisory": {"advisory_id": parts[1], **named(a["package"]),
                                 "ranges": self.original[parts[1]],
                                 "severity": a["severity"], "likelihood": a["likelihood"],
                                 "published_day": a["published_day"],
                                 "exploited_day": a["exploited_day"]}}
        raise AssertionError(path)


def seeds(text):
    out = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += range(int(a), int(b) + 1)
        else:
            out.append(int(part))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="1-10")
    parser.add_argument("--policies", default="starting,improved")
    parser.add_argument("--size", choices=("sample", "largest"), default="sample")
    parser.add_argument("--sim", default=str(DEFAULT_SIM))
    parser.add_argument("--profile", choices=("standard", "shared", "staggered"), default="standard")
    parser.add_argument("--no-audit", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import held      # pylint: disable=import-outside-toplevel
    import world_2   # pylint: disable=import-outside-toplevel

    import world_3

    policies = args.policies.split(",")
    sizes = world_3.largest(args.profile) if args.size == "largest" else {}
    table = {p: [] for p in policies}
    print("seed  " + "  ".join(f"{p:>12}" for p in policies) + "   score(last vs first)  "
          "slowest plan")
    for seed in seeds(args.seeds):
        quarter = world_3.make_quarter(seed, profile=args.profile, **sizes)
        losses, slowest = [], 0.0
        for p in policies:
            model = Model(p)
            world = world_3.World(quarter, model, 3)
            world.play()
            if not args.no_audit:
                world_2.audit(world)  # current reads only. Historical audit runs over HTTP.
            losses.append(world.result.loss)
            table[p].append(world.result.loss)
            slowest = max(slowest, model.slowest)
        print(f"{seed:>4}  " + "  ".join(f"{x:>12}" for x in losses) +
              f"   {held.quarter_score(losses[-1], losses[0]):>6}   {slowest * 1000:7.1f} ms",
              flush=True)
    means = [statistics.mean(table[p]) for p in policies]
    print("mean  " + "  ".join(f"{m:>12.0f}" for m in means) +
          f"   {100 * (means[-1] / means[0] - 1):+.2f}% vs first; mean score "
          f"{statistics.mean(held.quarter_score(b, a) for a, b in zip(table[policies[0]], table[policies[-1]])):.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

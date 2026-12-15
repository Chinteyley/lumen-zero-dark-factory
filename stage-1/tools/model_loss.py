"""An in-process model of the service, for fast planner experiments only.

It answers exactly the requests world_1.World makes, with the same semantics as the spec, and
plans with app/planner.py. It does no validation, authentication or persistence: it is not the
service and is never shipped. tools/measure_loss.py measures the real containers; this model only
lets a policy be tried on many seeds in seconds.

    python stage-1/tools/model_loss.py --seeds 1-20 --policies starting,improved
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


def vt(text):
    return tuple(int(x) for x in text.split("."))


def vs(t):
    return ".".join(map(str, t))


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
        self.releases: dict[str, list] = {}
        self.advs: dict[str, dict] = {}
        self.by_package: dict[str, list] = {}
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
            lst = self.releases.setdefault(body["package"], [])
            lst.append(vt(body["version"]))
            lst.sort()
            return 201, {"release": body}
        if parts == ["advisories"]:
            aid = body["advisory_id"]
            self.advs[aid] = {"package": body["package"],
                              "ranges": [(None if r["introduced"] is None else vt(r["introduced"]),
                                          None if r["fixed"] is None else vt(r["fixed"]))
                                         for r in body["ranges"]],
                              "severity": body["severity"], "likelihood": body["likelihood"],
                              "published_day": day, "exploited_day": None}
            self.by_package.setdefault(body["package"], []).append(aid)
            for did, dep in self.deps.items():
                if body["package"] in dep["packages"]:
                    self.refresh(did, day)
            return 201, {"advisory": {}}
        if parts[0] == "advisories" and parts[2] == "exploited":
            self.advs[parts[1]]["exploited_day"] = day
            return 200, {"advisory": {}}
        if parts[0] == "deployments" and parts[2] == "scans":
            dep = self.deps[parts[1]]
            dep["packages"] = {p["package"]: vt(p["version"]) for p in body["packages"]}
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
                             "packages": dict(d["packages"])} for did, d in self.deps.items()}
        exposures = [{"deployment_id": did, "advisory_id": aid, **e}
                     for did, held in sorted(self.open.items())
                     for aid, e in sorted(held.items())]
        started = time.perf_counter()
        os.environ["PLANNER_POLICY"] = self.policy
        upgrades = planner.make_plan(day, slots, deployments, self.advs, exposures,
                                     self.releases)
        took = time.perf_counter() - started
        self.plan_seconds += took
        self.slowest = max(self.slowest, took)
        return [{"deployment_id": d, "package": p, "version": vs(v)} for d, p, v in upgrades]

    def get(self, path, token, **params):  # pylint: disable=unused-argument
        self.calls += 1
        parts = path.strip("/").split("/")
        if parts == ["exposures"]:
            rows = []
            for did in sorted(self.open):
                for aid in sorted(self.open[did]):
                    e = self.open[did][aid]
                    a = self.advs[aid]
                    rows.append({"deployment_id": did, "advisory_id": aid,
                                 "package": e["package"],
                                 "version": vs(self.deps[did]["packages"][e["package"]]),
                                 "opened_day": e["opened_day"], "fix_by": e["fix_by"],
                                 "exploited": a["exploited_day"] is not None,
                                 "overdue": self.day > e["fix_by"]})
            return {"exposures": rows, "has_more": False}
        if parts[0] == "deployments":
            d = self.deps[parts[1]]
            return {"deployment": {"deployment_id": parts[1], "team_id": d["team_id"],
                                   "criticality": d["criticality"], "windows": d["windows"],
                                   "packages": [{"package": p, "version": vs(v)}
                                                for p, v in sorted(d["packages"].items())],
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
            return {"advisory": {"advisory_id": parts[1], "package": a["package"],
                                 "ranges": [{"introduced": None if i is None else vs(i),
                                             "fixed": None if f is None else vs(f)}
                                            for i, f in a["ranges"]],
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
    parser.add_argument("--no-audit", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import held      # pylint: disable=import-outside-toplevel
    import world_1   # pylint: disable=import-outside-toplevel

    policies = args.policies.split(",")
    sizes = world_1.largest() if args.size == "largest" else {}
    table = {p: [] for p in policies}
    print("seed  " + "  ".join(f"{p:>12}" for p in policies) + "   score(last vs first)  "
          "slowest plan")
    for seed in seeds(args.seeds):
        quarter = world_1.make_quarter(seed, **sizes)
        losses, slowest = [], 0.0
        for p in policies:
            model = Model(p)
            world = world_1.World(quarter, model, 1)
            world.play()
            if not args.no_audit:
                world_1.audit(world)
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

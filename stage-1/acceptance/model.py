"""A reference model of Stage 1 state, written from the ledger, used as an oracle.

It tracks what each deployment runs, open exposures (with D4 continuity and D8 same-day
semantics), criticality and windows in force, and checks a plan against rules 3 and 4.
"""
from __future__ import annotations

from helpers import inside, tier, vt


class Model:
    def __init__(self, reset_body: dict):
        self.day = 0
        self.deps = {}
        for d in reset_body["deployments"]:
            self.deps[d["deployment_id"]] = {
                "team": d["team_id"], "crit": d["criticality"], "windows": set(d["windows"]),
                "packages": {}, "last_scan_day": None}
        self.releases: dict[str, set] = {}
        self.advisories: dict[str, dict] = {}
        self.open: dict[tuple, dict] = {}     # (dep, adv) -> {"opened", "fix_by"}
        self.by_pkg: dict[str, list] = {}     # package -> advisory ids

    # events --------------------------------------------------------------------------
    def accept(self, day):
        assert day >= self.day
        self.day = day

    def release(self, pkg, ver, day):
        self.accept(day)
        self.releases.setdefault(pkg, set()).add(ver)

    def advise(self, adv_id, pkg, ranges, severity, day):
        self.accept(day)
        self.advisories[adv_id] = {"package": pkg, "ranges": ranges, "severity": severity,
                                   "exploited_day": None}
        self.by_pkg.setdefault(pkg, []).append(adv_id)
        self._recompute(day, advs=[adv_id])

    def flag(self, adv_id, day):
        self.accept(day)
        self.advisories[adv_id]["exploited_day"] = day

    def scan(self, dep, running: dict, day):
        self.accept(day)
        self.deps[dep]["packages"] = dict(running)
        self.deps[dep]["last_scan_day"] = day
        self._recompute(day, deps=[dep])

    def change(self, dep, day, criticality=None, windows=None):
        self.accept(day)
        if criticality is not None:
            self.deps[dep]["crit"] = criticality
        if windows is not None:
            self.deps[dep]["windows"] = set(windows)

    def _holds(self, dep, adv):
        a = self.advisories[adv]
        ver = self.deps[dep]["packages"].get(a["package"])
        return ver is not None and inside(ver, a["ranges"])

    def _recompute(self, day, deps=None, advs=None):
        for dep in deps or list(self.deps):
            for adv in advs or list(self.advisories):
                a = self.advisories[adv]
                key = (dep, adv)
                holds = self._holds(dep, adv)
                if holds and key not in self.open:
                    self.open[key] = {"opened": day, "fix_by": day + tier(a["severity"])}
                elif not holds and key in self.open:
                    del self.open[key]

    # views ---------------------------------------------------------------------------
    def exposures(self, team=None):
        out = []
        for (dep, adv) in sorted(self.open):
            if team is not None and self.deps[dep]["team"] != team:
                continue
            a, o = self.advisories[adv], self.open[(dep, adv)]
            out.append({"deployment_id": dep, "advisory_id": adv, "package": a["package"],
                        "version": self.deps[dep]["packages"][a["package"]],
                        "opened_day": o["opened"], "fix_by": o["fix_by"],
                        "exploited": a["exploited_day"] is not None,
                        "overdue": self.day > o["fix_by"]})
        return out

    def weight(self, dep, adv, d):
        a, o = self.advisories[adv], self.open[(dep, adv)]
        w = self.deps[dep]["crit"] * a["severity"]
        if a["exploited_day"] is not None and a["exploited_day"] <= d:
            w *= 10
        if d > o["fix_by"]:
            w *= 5
        return w

    def summary(self):
        ex = self.exposures()
        return {"day": self.day, "open_exposures": len(ex),
                "overdue": sum(e["overdue"] for e in ex),
                "exploited_open": sum(e["exploited"] for e in ex),
                "risk": sum(self.weight(e["deployment_id"], e["advisory_id"], self.day)
                            for e in ex)}

    def deployment(self, dep):
        d = self.deps[dep]
        return {"deployment_id": dep, "team_id": d["team"], "criticality": d["crit"],
                "windows": sorted(d["windows"]),
                "packages": [{"package": p, "version": v}
                             for p, v in sorted(d["packages"].items())],
                "last_scan_day": d["last_scan_day"]}

    # plan rules ----------------------------------------------------------------------
    def closing_versions(self, dep, pkg):
        """Released versions newer than what `dep` runs of `pkg` that close at least one
        open exposure of `dep` on `pkg`."""
        cur = self.deps[dep]["packages"][pkg]
        advs = [adv for adv in self.by_pkg.get(pkg, ()) if (dep, adv) in self.open]
        out = []
        for v in self.releases.get(pkg, ()):
            if vt(v) > vt(cur) and any(not inside(v, self.advisories[a]["ranges"])
                                       for a in advs):
                out.append(v)
        return out

    def check_plan(self, plan: dict, day: int, slots: int):
        """Assert rules 3 and 4 (L003–L008) for `plan`, against the state before it."""
        assert plan["day"] == day and plan["slots"] == slots, plan
        ups = plan["upgrades"]
        assert isinstance(ups, list)
        assert len(ups) <= slots, f"L006: {len(ups)} upgrades > slots {slots}"
        seen = set()
        for u in ups:
            assert set(u) == {"deployment_id", "package", "version"}, u
            dep, pkg, ver = u["deployment_id"], u["package"], u["version"]
            assert dep in self.deps, f"unknown deployment in plan: {u}"
            assert (day % 7) in self.deps[dep]["windows"], f"L003 window: {u} on day {day}"
            cur = self.deps[dep]["packages"].get(pkg)
            assert cur is not None, f"L004 package not run: {u}"
            assert ver in self.releases.get(pkg, ()), f"L005 not released: {u}"
            assert vt(ver) > vt(cur), f"L005 not newer than {cur}: {u}"
            assert (dep, pkg) not in seen, f"L007 two upgrades for {(dep, pkg)}"
            seen.add((dep, pkg))
        if len(ups) < slots:
            for dep, d in self.deps.items():
                if (day % 7) not in d["windows"]:
                    continue
                for pkg in d["packages"]:
                    if (dep, pkg) in seen:
                        continue
                    closers = self.closing_versions(dep, pkg)
                    assert not closers, (
                        f"L008: plan has {len(ups)} < {slots} upgrades but {dep}/{pkg} could "
                        f"be upgraded to {sorted(closers, key=vt)} closing an open exposure")

    def carry_out(self, plan: dict, day: int):
        """What the teams run after doing the plan's upgrades (the scans the test sends)."""
        after = {}
        for u in plan["upgrades"]:
            running = after.setdefault(u["deployment_id"],
                                       dict(self.deps[u["deployment_id"]]["packages"]))
            running[u["package"]] = u["version"]
        return after

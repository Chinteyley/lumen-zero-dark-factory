"""A reference model of Stage 2 state, written from the ledger, used as an oracle.

Packages are keyed by (ecosystem, name); a plain string key means ("plain", name). It
tracks what each deployment runs (as the scan wrote it), open exposures (D4 continuity, D8
same-day semantics), criticality and windows in force, yanks and freezes, checks a plan
against rules 3 and 4 counted in slots (L250-L253, L265, L275), and computes the stage-2
starting policy (L310-L313, D27).
"""
from __future__ import annotations

import versions as V
from helpers import tier


def pk(p):
    return p if isinstance(p, tuple) else ("plain", p)


class Model:
    def __init__(self, reset_body: dict):
        self.day = 0
        self.deps = {}
        for d in reset_body["deployments"]:
            self.deps[d["deployment_id"]] = {
                "team": d["team_id"], "crit": d["criticality"], "windows": set(d["windows"]),
                "packages": {}, "last_scan_day": None, "freezes": []}
        self.releases: dict[tuple, list] = {}      # key -> released texts
        self.yanked: dict[tuple, list] = {}        # key -> released texts yanked
        self.advisories: dict[str, dict] = {}
        self.open: dict[tuple, dict] = {}          # (dep, adv) -> {"opened", "fix_by"}
        self.by_pkg: dict[tuple, list] = {}

    # events --------------------------------------------------------------------------
    def accept(self, day):
        assert day >= self.day
        self.day = day

    def released_text(self, p, v):
        """The released text that is the same version as `v`, or None."""
        p = pk(p)
        for r in self.releases.get(p, ()):
            if V.same(p[0], r, v):
                return r
        return None

    def is_yanked(self, p, v):
        p = pk(p)
        return any(V.same(p[0], y, v) for y in self.yanked.get(p, ()))

    def release(self, p, ver, day):
        p = pk(p)
        assert self.released_text(p, ver) is None
        self.accept(day)
        self.releases.setdefault(p, []).append(ver)

    def yank(self, p, ver, day):
        p = pk(p)
        text = self.released_text(p, ver)
        assert text is not None and not self.is_yanked(p, text)
        self.accept(day)
        self.yanked.setdefault(p, []).append(text)
        return text

    def freeze(self, dep, frm, until, day):
        self.accept(day)
        self.deps[dep]["freezes"].append((frm, until))

    def advise(self, adv_id, p, ranges, severity, day):
        p = pk(p)
        self.accept(day)
        self.advisories[adv_id] = {"package": p, "ranges": ranges, "severity": severity,
                                   "exploited_day": None}
        self.by_pkg.setdefault(p, []).append(adv_id)
        self._recompute(day, advs=[adv_id])

    def flag(self, adv_id, day):
        self.accept(day)
        self.advisories[adv_id]["exploited_day"] = day

    def scan(self, dep, running: dict, day):
        self.accept(day)
        self.deps[dep]["packages"] = {pk(p): v for p, v in running.items()}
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
        return ver is not None and V.inside(a["package"][0], ver, a["ranges"])

    def _recompute(self, day, deps=None, advs=None):
        for dep in deps or list(self.deps):
            for adv in advs or list(self.advisories):
                key = (dep, adv)
                holds = self._holds(dep, adv)
                if holds and key not in self.open:
                    sev = self.advisories[adv]["severity"]
                    self.open[key] = {"opened": day, "fix_by": day + tier(sev)}
                elif not holds and key in self.open:
                    del self.open[key]

    # views ---------------------------------------------------------------------------
    def exposures(self, team=None, ecosystem=None):
        out = []
        for (dep, adv) in sorted(self.open):
            if team is not None and self.deps[dep]["team"] != team:
                continue
            a, o = self.advisories[adv], self.open[(dep, adv)]
            eco, name = a["package"]
            if ecosystem is not None and eco != ecosystem:
                continue
            out.append({"deployment_id": dep, "advisory_id": adv, "ecosystem": eco,
                        "package": name,
                        "version": self.deps[dep]["packages"][a["package"]],
                        "opened_day": o["opened"], "fix_by": o["fix_by"],
                        "exploited": a["exploited_day"] is not None,
                        "overdue": self.day > o["fix_by"],
                        # stage 3 (L411): with no requirements every package is top-level
                        "via": [name],
                        # stage 4 (L566): no acceptance covers the day read
                        "accepted_until": None})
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
                "packages": [{"ecosystem": e, "package": p, "version": v}
                             for (e, p), v in sorted(d["packages"].items())],
                "last_scan_day": d["last_scan_day"]}

    # plan rules ----------------------------------------------------------------------
    def plannable(self, dep, day):
        d = self.deps[dep]
        return (day % 7) in d["windows"] and not any(f <= day <= u for f, u in d["freezes"])

    def targets(self, p):
        """Released, not yanked texts of package `p`."""
        p = pk(p)
        return [r for r in self.releases.get(p, ()) if not self.is_yanked(p, r)]

    def closing_versions(self, dep, p):
        p = pk(p)
        eco = p[0]
        cur = self.deps[dep]["packages"][p]
        advs = [adv for adv in self.by_pkg.get(p, ()) if (dep, adv) in self.open]
        return [v for v in self.targets(p)
                if V.older(eco, cur, v)
                and any(not V.inside(eco, v, self.advisories[a]["ranges"]) for a in advs)]

    @staticmethod
    def slot_ids(ups):
        ids = []
        for i, u in enumerate(ups):
            eco = u.get("ecosystem", "plain")
            if eco == "plain":
                ids.append(("plain-upgrade", i))
            else:
                ids.append((eco, u["package"], V.group(eco, u["version"])))
        return ids

    def slots_used(self, ups):
        return len(set(self.slot_ids(ups)))

    def check_plan(self, plan: dict, day: int, slots: int):
        """Assert rules 3 and 4 in slots (L003-L008, L250-L253, L265, L275)."""
        assert plan["day"] == day and plan["slots"] == slots, plan
        ups = plan["upgrades"]
        assert isinstance(ups, list)
        used = self.slots_used(ups)
        assert used <= slots, f"L252: {len(ups)} upgrades take {used} slots > {slots}"
        seen = set()
        for u in ups:
            assert set(u) == {"deployment_id", "ecosystem", "package", "version"}, f"L255: {u}"
            dep, p, ver = u["deployment_id"], (u["ecosystem"], u["package"]), u["version"]
            assert dep in self.deps, f"unknown deployment in plan: {u}"
            assert (day % 7) in self.deps[dep]["windows"], f"L003 window: {u} on day {day}"
            assert self.plannable(dep, day), f"L275 frozen: {u} on day {day}"
            cur = self.deps[dep]["packages"].get(p)
            assert cur is not None, f"L004 package not run: {u}"
            assert ver in self.releases.get(p, ()), \
                f"L005/D20 not a released text: {u} (released {self.releases.get(p)})"
            assert not self.is_yanked(p, ver), f"L265 yanked target: {u}"
            assert V.older(p[0], cur, ver), f"L005 not newer than {cur}: {u}"
            assert (dep, p) not in seen, f"L007 two upgrades for {(dep, p)}"
            seen.add((dep, p))
        if used < slots:
            for dep, d in self.deps.items():
                if not self.plannable(dep, day):
                    continue
                for p in d["packages"]:
                    if (dep, p) in seen:
                        continue
                    closers = self.closing_versions(dep, p)
                    assert not closers, (
                        f"L253: plan takes {used} < {slots} slots but {dep}/{p} could be "
                        f"upgraded to {closers} closing an open exposure")

    def starting_plan(self, day: int, slots: int):
        """The stage-2 starting policy (L310-L313, D27) on the model's current state."""
        cands = []
        for (dep, adv) in self.open:
            if not self.plannable(dep, day):
                continue
            cands.append((-self.weight(dep, adv, day), dep, adv))
        cands.sort()
        ups, done = [], set()
        for _, dep, adv in cands:
            a = self.advisories[adv]
            p = a["package"]
            if (dep, p) in done:
                continue
            eco = p[0]
            cur = self.deps[dep]["packages"][p]
            options = sorted((v for v in self.targets(p) if V.older(eco, cur, v)
                              and not V.inside(eco, v, a["ranges"])),
                             key=lambda v: V.key(eco, v))
            for v in options:
                up = {"deployment_id": dep, "ecosystem": eco, "package": p[1], "version": v}
                if self.slots_used(ups + [up]) <= slots:
                    ups.append(up)
                    done.add((dep, p))
                    break
        return ups

    def carry_out(self, plan: dict, day: int):
        """What the teams run after doing the plan's upgrades (the scans the test sends)."""
        after = {}
        for u in plan["upgrades"]:
            running = after.setdefault(u["deployment_id"],
                                       dict(self.deps[u["deployment_id"]]["packages"]))
            running[(u.get("ecosystem", "plain"), u["package"])] = u["version"]
        return after

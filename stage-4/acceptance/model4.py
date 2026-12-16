"""A reference model of Stage 4 state, written from stage-4/LEDGER.md (L500-L595) and D42-D49.

It does not keep running state. It keeps the log of every request the service accepted (a
200 or 201, D46) in acceptance order, and answers each read by replaying that log:

* `known=k` keeps only the requests accepted before the first accepted request with a day
  greater than k (L552, D46);
* the kept requests with a day up to the day read (`as_of`, or the highest accepted day) are
  replayed in moment order, (day, acceptance order) (L530);
* a scan sets what its deployment runs from its moment on (L531, L542); an advisory has the
  ranges and severity of its last amendment up to the moment (L532) and covers nothing
  before publication or after withdrawal (L533); an exposure runs from the moment rule 2
  starts to hold until it stops, its opened_day the day of its first moment (L534, L535);
* fix_by uses the severity at the end of the day read (L536); `exploited` is the advisory's
  exploited_day as known (all kept flags, a late flag's `since` included) <= day read (L525);
* an acceptance covers its (deployment, advisory) pair on days from..until (L565, D48).

Plan checks reuse the stage-3 rule checker on a view of the present, with accepted exposures
left out of rule 4 (L568, D49).
"""
from __future__ import annotations

import copy

import versions as V
from helpers import tier
from model import pk
from model3 import Model3

NOW = None


class Model4:
    def __init__(self, reset_body: dict):
        self.body = reset_body
        self.log: list[dict] = []
        self.highest = 0
        self.team = {d["deployment_id"]: d["team_id"] for d in reset_body["deployments"]}
        self.dep_ids = sorted(self.team)

    # requests the service accepted ---------------------------------------------------------
    def _add(self, kind, day, **fields):
        assert isinstance(day, int)
        self.highest = max(self.highest, day)
        self.log.append({"seq": len(self.log), "kind": kind, "day": day, **fields})

    def release(self, p, ver, day, requires=None):
        self._add("release", day, p=pk(p), ver=ver, requires=list(requires or []))

    def yank(self, p, ver, day):
        self._add("yank", day, p=pk(p), ver=ver)

    def freeze(self, dep, frm, until, day):
        self._add("freeze", day, dep=dep, frm=frm, until=until)

    def advise(self, adv, p, ranges, severity, day, likelihood=100):
        self._add("advise", day, adv=adv, p=pk(p), ranges=copy.deepcopy(ranges),
                  severity=severity, likelihood=likelihood)

    def amend(self, adv, day, ranges=None, severity=None):
        self._add("amend", day, adv=adv, ranges=copy.deepcopy(ranges), severity=severity)

    def withdraw(self, adv, day):
        self._add("withdraw", day, adv=adv)

    def flag(self, adv, day, since=None):
        self._add("flag", day, adv=adv, exploited_day=day if since is None else since)

    def scan(self, dep, running: dict, day):
        self._add("scan", day, dep=dep, running={pk(p): v for p, v in running.items()})

    def change(self, dep, day, criticality=None, windows=None):
        self._add("change", day, dep=dep, crit=criticality, windows=windows)

    def acceptance(self, dep, adv, until, day):
        self._add("acceptance", day, dep=dep, adv=adv, until=until)

    def plan(self, day):
        self._add("plan", day)

    def other(self, day):
        """Any other accepted request with a day (tokens): it only moves the clock (L509)."""
        self._add("other", day)

    # reads ---------------------------------------------------------------------------------
    def kept(self, known=None):
        if known is None:
            return self.log
        for e in self.log:
            if e["day"] > known:
                return self.log[:e["seq"]]
        return self.log

    def state(self, as_of=None, known=None) -> "State":
        assert known is None or as_of is not None
        day = self.highest if as_of is None else as_of
        return State(self, self.kept(known), day)

    def exposures(self, as_of=None, known=None, team=None, ecosystem=None):
        return self.state(as_of, known).exposures(team, ecosystem)

    def summary(self, as_of=None, known=None):
        return self.state(as_of, known).summary()

    def deployment(self, dep, as_of=None):
        return self.state(as_of).deployment(dep)

    def advisory(self, adv):
        return self.state().advisory(adv)

    def is_open(self, dep, adv):
        return (dep, adv) in self.state().open

    # plans ---------------------------------------------------------------------------------
    def rules_view(self) -> Model3:
        """The present as a stage-3 model, with accepted exposures left out (L568, D49)."""
        s = self.state()
        m = Model3(self.body)
        m.day = s.day
        for e in s.events:
            if e["kind"] == "release":
                m.releases.setdefault(e["p"], []).append(e["ver"])
                m.reqs.setdefault(e["p"], []).append(
                    (e["ver"], [((e["p"][0], r["package"]), r["range"]) for r in e["requires"]]))
            elif e["kind"] == "yank":
                text = next(r for r in m.releases[e["p"]] if V.same(e["p"][0], r, e["ver"]))
                m.yanked.setdefault(e["p"], []).append(text)
            elif e["kind"] == "freeze":
                m.deps[e["dep"]]["freezes"].append((e["frm"], e["until"]))
        for dep, d in m.deps.items():
            d["packages"] = dict(s.packages[dep])
            d["crit"] = s.crit[dep]
            d["windows"] = set(s.windows[dep])
            d["last_scan_day"] = s.last_scan[dep]
        for adv, a in s.adv.items():
            if a["withdrawn_day"] is None:
                m.advisories[adv] = {"package": a["p"], "ranges": a["ranges"],
                                     "severity": a["severity"],
                                     "exploited_day": a["exploited_day"]}
                m.by_pkg.setdefault(a["p"], []).append(adv)
        for (dep, adv), opened in s.open.items():
            if s.accepted_until(dep, adv) is None:
                m.open[(dep, adv)] = {"opened": opened,
                                      "fix_by": opened + tier(s.adv[adv]["severity"])}
        return m

    def check_plan(self, plan: dict, day: int, slots: int):
        self.rules_view().check_plan(plan, day, slots)

    def carry_out(self, plan: dict) -> dict:
        s = self.state()
        after = {}
        for u in plan["upgrades"]:
            running = after.setdefault(u["deployment_id"], dict(s.packages[u["deployment_id"]]))
            running[(u["ecosystem"], u["package"])] = u["version"]
        return after


class State:
    """The service's state at the end of day `day`, from the kept requests."""

    def __init__(self, model: Model4, kept: list[dict], day: int):
        self.model, self.day = model, day
        self.events = sorted((e for e in kept if e["day"] <= day),
                             key=lambda e: (e["day"], e["seq"]))
        body = model.body
        self.crit = {d["deployment_id"]: d["criticality"] for d in body["deployments"]}
        self.windows = {d["deployment_id"]: sorted(d["windows"]) for d in body["deployments"]}
        self.packages = {d: {} for d in model.team}
        self.last_scan = {d: None for d in model.team}
        self.reqs: dict[tuple, list] = {}
        self.adv: dict[str, dict] = {}
        self.open: dict[tuple, int] = {}
        self.accepts: list[dict] = []
        # exploited_day as known: every kept flag, whatever its day (L525, L538)
        self.exploited = {e["adv"]: e["exploited_day"] for e in kept if e["kind"] == "flag"}
        for e in self.events:
            getattr(self, "_" + e["kind"], lambda e: None)(e)

    # replay -------------------------------------------------------------------------------
    def _release(self, e):
        self.reqs.setdefault(e["p"], []).append(
            (e["ver"], [((e["p"][0], r["package"]), r["range"]) for r in e["requires"]]))

    def _advise(self, e):
        self.adv[e["adv"]] = {"p": e["p"], "ranges": e["ranges"], "severity": e["severity"],
                              "likelihood": e["likelihood"], "published_day": e["day"],
                              "amended_day": None, "withdrawn_day": None,
                              "exploited_day": None}
        self._recompute(advs=[e["adv"]], day=e["day"])

    def _amend(self, e):
        a = self.adv[e["adv"]]
        if e["ranges"] is not None:
            a["ranges"] = e["ranges"]
        if e["severity"] is not None:
            a["severity"] = e["severity"]
        a["amended_day"] = e["day"]
        self._recompute(advs=[e["adv"]], day=e["day"])

    def _withdraw(self, e):
        self.adv[e["adv"]]["withdrawn_day"] = e["day"]
        self._recompute(advs=[e["adv"]], day=e["day"])

    def _flag(self, e):
        pass   # exploited_day is taken from every kept flag (see __init__)

    def _scan(self, e):
        self.packages[e["dep"]] = dict(e["running"])
        prev = self.last_scan[e["dep"]]
        self.last_scan[e["dep"]] = e["day"] if prev is None else max(prev, e["day"])
        self._recompute(deps=[e["dep"]], day=e["day"])

    def _change(self, e):
        if e["crit"] is not None:
            self.crit[e["dep"]] = e["crit"]
        if e["windows"] is not None:
            self.windows[e["dep"]] = sorted(set(e["windows"]))

    def _acceptance(self, e):
        self.accepts.append({"dep": e["dep"], "adv": e["adv"], "from": e["day"],
                             "until": e["until"]})

    def _holds(self, dep, adv):
        a = self.adv[adv]
        if a["withdrawn_day"] is not None:
            return False
        ver = self.packages[dep].get(a["p"])
        return ver is not None and V.inside(a["p"][0], ver, a["ranges"])

    def _recompute(self, day, deps=None, advs=None):
        for dep in deps or self.model.dep_ids:
            for adv in advs or list(self.adv):
                holds = self._holds(dep, adv)
                if holds and (dep, adv) not in self.open:
                    self.open[(dep, adv)] = day
                elif not holds and (dep, adv) in self.open:
                    del self.open[(dep, adv)]

    # views --------------------------------------------------------------------------------
    def exploited_day(self, adv):
        return self.exploited.get(adv)

    def is_exploited(self, adv):
        x = self.exploited_day(adv)
        return x is not None and x <= self.day

    def accepted_until(self, dep, adv):
        covering = [a["until"] for a in self.accepts if a["dep"] == dep and a["adv"] == adv
                    and a["from"] <= self.day <= a["until"]]
        return max(covering) if covering else None

    def fix_by(self, dep, adv):
        return self.open[(dep, adv)] + tier(self.adv[adv]["severity"])

    def needs(self, p, v):
        for text, wanted in self.reqs.get(p, ()):
            if V.same(p[0], text, v):
                return wanted
        return []

    def via(self, running: dict) -> dict:
        edges = {k: [d for d, _ in self.needs(k, v) if d in running] for k, v in running.items()}
        required = {d for ds in edges.values() for d in ds}
        out = {k: set() for k in running}
        for top in set(running) - required:
            seen, stack = set(), [top]
            while stack:
                k = stack.pop()
                if k in seen:
                    continue
                seen.add(k)
                out[k].add(top[1])
                stack.extend(edges[k])
        return {k: sorted(v) for k, v in out.items()}

    def exposures(self, team=None, ecosystem=None):
        rows, vias = [], {}
        for dep, adv in sorted(self.open):
            if team is not None and self.model.team[dep] != team:
                continue
            a = self.adv[adv]
            eco, name = a["p"]
            if ecosystem is not None and eco != ecosystem:
                continue
            if dep not in vias:
                vias[dep] = self.via(self.packages[dep])
            fix_by = self.fix_by(dep, adv)
            until = self.accepted_until(dep, adv)
            rows.append({"deployment_id": dep, "advisory_id": adv, "ecosystem": eco,
                         "package": name, "version": self.packages[dep][a["p"]],
                         "opened_day": self.open[(dep, adv)], "fix_by": fix_by,
                         "exploited": self.is_exploited(adv),
                         "overdue": self.day > fix_by and until is None,
                         "via": vias[dep][a["p"]], "accepted_until": until})
        return rows

    def weight(self, dep, adv):
        if self.accepted_until(dep, adv) is not None:
            return 0
        w = self.crit[dep] * self.adv[adv]["severity"]
        if self.is_exploited(adv):
            w *= 10
        if self.day > self.fix_by(dep, adv):
            w *= 5
        return w

    def summary(self):
        ex = self.exposures()
        return {"day": self.day, "open_exposures": len(ex),
                "overdue": sum(e["overdue"] for e in ex),
                "exploited_open": sum(e["exploited"] for e in ex),
                "risk": sum(self.weight(e["deployment_id"], e["advisory_id"]) for e in ex)}

    def deployment(self, dep):
        return {"deployment_id": dep, "team_id": self.model.team[dep],
                "criticality": self.crit[dep], "windows": list(self.windows[dep]),
                "packages": [{"ecosystem": e, "package": p, "version": v}
                             for (e, p), v in sorted(self.packages[dep].items())],
                "last_scan_day": self.last_scan[dep]}

    def advisory(self, adv):
        a = self.adv[adv]
        return {"advisory_id": adv, "ecosystem": a["p"][0], "package": a["p"][1],
                "ranges": a["ranges"], "severity": a["severity"],
                "likelihood": a["likelihood"], "published_day": a["published_day"],
                "exploited_day": self.exploited_day(adv), "amended_day": a["amended_day"],
                "withdrawn_day": a["withdrawn_day"]}

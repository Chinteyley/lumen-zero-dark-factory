"""A stage-4 driver: each action goes to the service and, when the service accepts it, to the
independent model (model4.py). `compare` checks every read the stage-4 ledger defines
against the model: exposures (ops, each team, each ecosystem), summary, deployments and
advisories, now, for every `as_of`, and for every (known, as_of) pair."""
from __future__ import annotations

import helpers as h
from helpers import ok
from model4 import Model4

TEAMS = {"t1": h.T1, "t2": h.T2}


def pkey(p):
    return p if isinstance(p, tuple) else ("plain", p)


class S4:
    def __init__(self, w: h.World, body: dict | None = None):
        self.w = w
        self.m = Model4(body or w.body)
        self.advs: list[str] = []
        self.teams = {}

    # actions (each asserts the service accepted it) ------------------------------------
    def rel(self, pkg, v, day=0, eco="plain", requires=()):
        ok(self.w.release(pkg, v, day, eco=eco, requires=list(requires)), 201)
        self.m.release((eco, pkg), v, day, list(requires))

    def adv(self, adv_id, pkg="libz", ranges=None, severity=50, day=0, eco="plain",
            fixed=None, introduced=None, likelihood=100):
        if ranges is None:
            ranges = [{"introduced": introduced, "fixed": fixed or "2.0.0"}]
        r = ok(self.w.advise(adv_id, package=pkg, ranges=ranges, severity=severity, day=day,
                             eco=eco, likelihood=likelihood), 201)
        self.m.advise(adv_id, (eco, pkg), ranges, severity, day, likelihood)
        self.advs.append(adv_id)
        return r["advisory"]

    def amend(self, adv_id, day, **kw):
        r = ok(self.w.amend(adv_id, day, **kw))
        self.m.amend(adv_id, day, kw.get("ranges"), kw.get("severity"))
        return r["advisory"]

    def withdraw(self, adv_id, day):
        r = ok(self.w.withdraw(adv_id, day))
        self.m.withdraw(adv_id, day)
        return r["advisory"]

    def flag(self, adv_id, day, since=None):
        r = ok(self.w.flag(adv_id, day, **({} if since is None else {"since": since})))
        self.m.flag(adv_id, day, since)
        return r["advisory"]

    def scan(self, dep, running, day):
        run = {pkey(p): v for p, v in running.items()}
        r = ok(self.w.scan(dep, day, run))
        self.m.scan(dep, run, day)
        return r["deployment"]

    def change(self, dep, day, **kw):
        ok(self.w.change(dep, day, **kw))
        self.m.change(dep, day, **kw)

    def accept(self, dep, adv_id, until, day, caller=None):
        r = ok(self.w.accept(dep, adv_id, until, day, caller=caller), 201)
        self.m.acceptance(dep, adv_id, until, day)
        return r["acceptance"]

    def plan(self, day, slots, check=True):
        p = ok(self.w.plan(day, slots), 201)["plan"]
        self.m.plan(day)
        if check:
            self.m.check_plan(p, day, slots)
        return p

    def freeze(self, dep, frm, until, day):
        ok(self.w.freeze(dep, frm, until, day), 201)
        self.m.freeze(dep, frm, until, day)

    def yank(self, pkg, v, day, eco="plain"):
        ok(self.w.yank(pkg, v, day, eco=eco))
        self.m.yank((eco, pkg), v, day)

    # reads ------------------------------------------------------------------------------
    def client(self, team):
        if team not in self.teams:
            self.teams[team] = self.w.client(TEAMS[team])
        return self.teams[team]

    def compare_read(self, as_of=None, known=None, ecos=("plain",), where=""):
        w, m = self.w, self.m
        params = {}
        if as_of is not None:
            params["as_of"] = as_of
        if known is not None:
            params["known"] = known
        tag = f"{where} as_of={as_of} known={known}"
        got = w.exposures(**params)
        want = m.exposures(as_of, known)
        assert got == want, f"exposures {tag}\n got  {got}\n want {want}"
        assert ok(w.ops.get("/summary", params=params or None)) == m.summary(as_of, known), \
            f"summary {tag}"
        for team in TEAMS:
            assert w.exposures(self.client(team), **params) == \
                m.exposures(as_of, known, team=team), f"team {team} {tag}"
        for eco in ecos:
            assert w.exposures(ecosystem=eco, **params) == \
                m.exposures(as_of, known, ecosystem=eco), f"ecosystem {eco} {tag}"
        if known is None:
            for dep in m.dep_ids:
                assert w.deployment(dep, as_of=as_of) == m.deployment(dep, as_of), \
                    f"deployment {dep} {tag}"

    def compare_now(self, where=""):
        self.compare_read(where=where)
        for a in self.advs:
            assert ok(self.w.ops.get(f"/advisories/{a}"))["advisory"] == self.m.advisory(a), \
                f"advisory {a} {where}"

    def compare_all(self, ecos=("plain",), known_days=None, where=""):
        """Every as_of 0..highest, and every (known, as_of) with as_of <= known <= highest
        (known_days limits the known values read)."""
        top = self.m.highest
        self.compare_now(where)
        for d in range(top + 1):
            self.compare_read(as_of=d, ecos=ecos, where=where)
        for k in (range(top + 1) if known_days is None else known_days):
            for d in range(k + 1):
                self.compare_read(as_of=d, known=k, ecos=ecos, where=where)

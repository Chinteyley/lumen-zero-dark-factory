"""A reference model of Stage 3 state, written from the ledger (L400-L444) and D30-D35.

Extends the stage-2 model with release requirements, `via` (top-level packages), rule 3's
requirement clauses and the replaced rule 4 (L420-L426), and the end-of-day history that
`as_of` reads (L430-L441, D35).
"""
from __future__ import annotations

import copy

import versions as V
from model import Model, pk


class Model3(Model):
    def __init__(self, reset_body: dict):
        super().__init__(reset_body)
        self.reqs: dict[tuple, list] = {}      # key -> [(released text, [(dep key, range)])]
        self.ends: dict[int, dict] = {}        # day -> state at the end of that day (D35)

    # history ---------------------------------------------------------------------------
    def accept(self, day):
        assert day >= self.day
        if day > self.day:
            snap = self._snap()
            for d in range(self.day, day):
                self.ends[d] = snap
        self.day = day

    def _snap(self):
        return copy.deepcopy({"deps": self.deps, "open": self.open,
                              "advisories": self.advisories})

    def at(self, d: int) -> "Model3":
        """A view of the model as it stood at the end of day `d` (d <= highest day)."""
        assert 0 <= d <= self.day
        view = copy.copy(self)
        if d < self.day:
            snap = self.ends[d]
            view.deps, view.open, view.advisories = snap["deps"], snap["open"], \
                snap["advisories"]
        view.day = d
        return view

    # requirements ----------------------------------------------------------------------
    def release(self, p, ver, day, requires=None):
        p = pk(p)
        super().release(p, ver, day)
        self.reqs.setdefault(p, []).append(
            (ver, [((p[0], r["package"]), r["range"]) for r in (requires or [])]))

    def needs(self, p, v):
        """What the release of `p` that is the same version as `v` requires (L408, D31)."""
        p = pk(p)
        for text, wanted in self.reqs.get(p, ()):
            if V.same(p[0], text, v):
                return wanted
        return []

    def holds(self, dep_key, running_version, rng):
        """L409: a requirement holds when the required package runs inside its range."""
        return running_version is not None and V.inside(dep_key[0], running_version, [rng])

    def via(self, running: dict) -> dict:
        """L410-L415: for each package key run, the sorted names of the top-level packages
        that reach it (edges between packages run, whether or not they hold, D32)."""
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

    # views -----------------------------------------------------------------------------
    def exposures(self, team=None, ecosystem=None):
        rows = super().exposures(team=team, ecosystem=ecosystem)
        cache = {}
        for r in rows:
            dep = r["deployment_id"]
            if dep not in cache:
                cache[dep] = self.via(self.deps[dep]["packages"])
            r["via"] = cache[dep][(r["ecosystem"], r["package"])]
        return rows

    # plan rules ------------------------------------------------------------------------
    def broken(self, dep, ups):
        """The first requirement of or on a package `ups` move on `dep` that does not hold
        once they are carried out together (L420-L422), or None."""
        running = dict(self.deps[dep]["packages"])
        moved = set()
        for u in ups:
            if u["deployment_id"] == dep:
                key = (u.get("ecosystem", "plain"), u["package"])
                running[key] = u["version"]
                moved.add(key)
        for key, v in running.items():
            for d, rng in self.needs(key, v):
                if (key in moved or d in moved) and not self.holds(d, running.get(d), rng):
                    return key, v, d, rng, running.get(d)
        return None

    def _newer(self, dep, p, done):
        cur = self.deps[dep]["packages"].get(p)
        if cur is None or (dep, p) in done:
            return []
        return [v for v in self.targets(p) if V.older(p[0], cur, v)]

    def closing_set(self, ups, slots, done, dep, targets, p):
        """Rule 4 (L423): a set of upgrades of `dep`, moving `p` to one of `targets`, that rule
        3 lets join `ups` together within `slots`, or None. A broken requirement is mended by
        moving the required package into range or the requiring one to a newer release."""
        seen = set()

        def search(chosen):
            fz = frozenset(chosen.items())
            if fz in seen:
                return None
            seen.add(fz)
            extra = [{"deployment_id": dep, "ecosystem": k[0], "package": k[1], "version": v}
                     for k, v in chosen.items()]
            if self.slots_used(ups + extra) > slots:
                return None
            problem = self.broken(dep, ups + extra)
            if problem is None:
                return extra
            holder, _, need, rng, _ = problem
            options = [(need, v) for v in self._newer(dep, need, done)
                       if need not in chosen and V.inside(need[0], v, [rng])]
            options += [(holder, v) for v in self._newer(dep, holder, done)
                        if holder not in chosen]
            for k, v in options:
                found = search({**chosen, k: v})
                if found:
                    return found
            return None

        for v in targets:
            found = search({p: v})
            if found:
                return found
        return None

    def check_plan(self, plan: dict, day: int, slots: int):
        """Rules 3 and 4 as stage 3 has them (L003-L007, L250-L255, L265, L275, L420-L423)."""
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
        for dep in sorted({u["deployment_id"] for u in ups}):
            problem = self.broken(dep, ups)
            assert problem is None, (
                f"L420/L421: on {dep} {problem[0]} {problem[1]} requires {problem[2]} in "
                f"{problem[3]}, which would run {problem[4]}: {ups}")
        if used < slots:
            for (dep, adv) in sorted(self.open):
                a = self.advisories[adv]
                p = a["package"]
                if not self.plannable(dep, day) or (dep, p) in seen:
                    continue
                cur = self.deps[dep]["packages"][p]
                closers = [v for v in self.targets(p) if V.older(p[0], cur, v)
                           and not V.inside(p[0], v, a["ranges"])]
                found = self.closing_set(ups, slots, seen, dep, closers, p)
                assert not found, (
                    f"L423: plan takes {used} < {slots} slots but {found} would close "
                    f"{dep}/{adv}: {ups}")

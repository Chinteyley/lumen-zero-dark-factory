"""Stage 4 policy experiments using only the model's received requests.

Run from stage-4 with the harness Python. The enumerating control must
reproduce the checkout's actual plans before comparing experimental scores.
No experiment has access to future events, hidden state or the play key.
"""
from __future__ import annotations

import argparse
import statistics
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import model_loss
import policy_trial
from app import planner

VARIANTS = ("control", "expiry", "since", "severity", "retry")


class Experiment(model_loss.Model):
    def __init__(self, variant):
        super().__init__("improved")
        self.variant = variant

    def reset(self, body):
        super().reset(body)
        self.planned = {}
        self.delays = []

    def post(self, path, token, body, key):
        status, answer = super().post(path, token, body, key)
        if path.endswith("/exploited") and status == 200:
            self.delays.append(body["day"] - body.get("since", body["day"]))
        return status, answer

    def forecast(self, day, aid, due, until):
        """Seven-day avoided loss per unit of criticality, fixed-point."""
        a = self.advs[aid]
        horizon = planner.HORIZON
        severity, likelihood, exploited = a["severity"], a["likelihood"], a["exploited_day"]
        risk = planner.credit(severity, likelihood, exploited, due, day, horizon)
        if until is not None:
            if self.variant != "expiry" or until >= day + horizon - 1:
                return 0
            # First charged day is until + 1. Subtract the inclusive free prefix.
            return risk - planner.credit(severity, likelihood, exploited, due,
                                         day, until - day + 1)
        if self.variant == "since" and exploited is None and self.delays:
            # A late flag can mean exploitation is already in progress. Use
            # observed mean reporting lag and the reported likelihood to
            # estimate additional unreported days, capped by advisory age.
            lag = min(sum(self.delays), (day - a["published_day"]) * len(self.delays))
            risk += risk * likelihood * lag * (planner.EXPLOITED_FACTOR - 1) // (
                1000 * len(self.delays) * horizon)
        if self.variant == "severity" and a["amended_day"] is None:
            # A higher band can pull a deadline into the forecast. Allow a
            # 1-in-20 chance of a one-band increase before the next window.
            sooner = {180: 90, 90: 30, 30: 7}
            duration = planner.days_to_fix(severity)
            if duration in sooner:
                shifted = due - duration + sooner[duration]
                early = planner.credit(severity, likelihood, exploited, shifted, day, horizon)
                risk += (early - risk) // 20
        return risk

    def retry_factors(self, day):
        """Discount unresolved attempts and correlated missing reports."""
        attempts, confirmed = defaultdict(set), defaultdict(set)
        factors = {}
        for pair, (when, version) in self.planned.items():
            did, p = pair
            dep = self.deps[did]
            team = dep["team_id"]
            if when == day - 1:
                attempts[team].add(did)
                if dep["packages"].get(p) != version:
                    confirmed[team].add(did)
            if day - when <= 2 and dep["last_scan_day"] <= when and (
                    dep["packages"].get(p) == version):
                factors[pair] = 50
        unavailable = {t for t, deps in attempts.items() if len(deps) >= 2 and not confirmed[t]}
        return factors, unavailable

    def choose(self, day, slots, deployments, exposures):
        if not slots:
            return []
        pairs = defaultdict(list)
        for e in exposures:
            did, p = e["deployment_id"], e["package"]
            dep = deployments[did]
            if not dep["frozen"] and day % 7 in dep["windows"]:
                pairs[did, p].append(e)

        factors, unavailable = self.retry_factors(day) if self.variant == "retry" else ({}, set())
        fresh = {}
        covered = {}
        ranked = []
        for (did, p), held in pairs.items():
            dep = deployments[did]
            running = dep["packages"][p]
            scores, owed = {}, set()
            for e in held:
                aid = e["advisory_id"]
                scores[aid] = self.forecast(day, aid, e["fix_by"], self.until(did, aid))
                if not e["accepted"]:
                    owed.add(aid)
            best = None
            for v in planner.newer(self.releases, p, running):
                if (p, v) not in covered:
                    covered[p, v] = {a for a in self.by_package[p]
                                     if planner.inside(v, self.advs[a]["ranges"])}
                after = covered[p, v]
                for a in after - scores.keys():
                    if a not in fresh:
                        due = day + planner.days_to_fix(self.advs[a]["severity"])
                        fresh[a] = self.forecast(day, a, due, None)
                gain = sum(scores[a] for a in scores.keys() - after) - sum(
                    fresh[a] for a in after - scores.keys())
                if not (owed - after) and not (
                        self.variant == "expiry" and not owed and gain > 0):
                    continue
                if best is None or (gain, v) > best:
                    best = gain, v
            if best is None:
                continue
            gap = planner.next_window_gap(dep["windows"], day)
            value = best[0] * dep["criticality"] * (100 + planner.GAP_BONUS * (gap - 1))
            factor = 10 if self.deps[did]["team_id"] in unavailable else factors.get((did, p), 100)
            ranked.append((-(value * factor // 100), did, p, best[1]))
        if planner.has_dependencies(self.requires):
            result = planner.allocate_sets(day, ranked, deployments, self.advs, pairs,
                                           planner._Plan(slots, self.releases, self.requires))
        else:
            result = planner.allocate(slots, ranked)
        if self.variant in ("control", "retry"):
            inputs = deployments
            if self.variant == "control":
                inputs = {d: {k: v for k, v in dep.items()
                              if k not in ("team_id", "last_scan_day", "recent_attempts")}
                          for d, dep in deployments.items()}
            actual = super().choose(day, slots, inputs, exposures)
            if result != actual:
                raise AssertionError(f"{self.variant} differs from default on day {day}")
        for did, p, _ in result:
            self.planned[did, p] = day, deployments[did]["packages"][p]
        return result


def run(job):
    sim, profile, seed, variant = job
    sys.path.insert(0, sim)
    import world_4
    q = world_4.make_quarter(seed, profile=profile)
    loss, peak, _ = policy_trial.trial(q, planner, model=Experiment(variant))
    if peak >= 1:
        raise RuntimeError(f"{variant} took {peak:.3f} s")
    return profile, seed, variant, loss, peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", default=str(model_loss.DEFAULT_SIM))
    parser.add_argument("--seeds", default="611-613")
    parser.add_argument("--profiles", nargs="+",
                        default=["standard", "shared", "staggered", "interrupted"])
    parser.add_argument("--variants", nargs="+", choices=VARIANTS[1:], default=VARIANTS[1:])
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    variants = ["control", *args.variants]
    jobs = [(args.sim, p, s, v) for p in args.profiles for s in model_loss.seeds(args.seeds)
            for v in variants]
    losses = defaultdict(list)
    print("profile seed variant loss peak_ms", flush=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        for p, s, v, loss, peak in pool.map(run, jobs):
            print(p, s, v, loss, round(peak * 1000, 1), flush=True)
            losses[p, v].append(loss)
    for p in args.profiles:
        base = statistics.mean(losses[p, "control"])
        for v in variants:
            mean = statistics.mean(losses[p, v])
            print(p, "mean", v, f"{mean:.1f}", f"{100 * (mean / base - 1):+.3f}%")


if __name__ == "__main__":
    main()

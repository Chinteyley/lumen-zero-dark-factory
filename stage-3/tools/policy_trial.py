"""Single-process policy experiment on Stage 3 quarters.

Run the simulator's plan checks and loss accounting for every day. Skip the
display comparisons and end-of-day history copies (covered by HTTP tests).
Cache advisory matches per release until the next publication.
"""
from __future__ import annotations

import argparse
import collections
import statistics
import subprocess
import sys
import types
from pathlib import Path

import model_loss
from app import planner


def load_reference(rev):
    source = subprocess.check_output(
        ["git", "show", rev + ":stage-3/app/planner.py"], cwd=Path(__file__).parent)
    mod = types.ModuleType("reference")
    exec(compile(source, rev + "/planner.py", "exec"), mod.__dict__)
    return mod


def trial(quarter, policy, diagnose=False):
    import world_1
    import world_3

    class Trial(world_3.World):
        def holding(self, deployment_id, packages):
            held = {}
            for p, v in (packages or {}).items():
                key = p, v, len(self.by_package.get(p, ()))
                if key not in matches:
                    matches[key] = super().holding(deployment_id, {p: v})
                held.update(matches[key])
            return held

        def compare(self):
            pass  # No read-side benchmarking in this experiment.

        def step(self):
            # The base step calls the Stage 3 rule checks via self.plan.
            return world_1.World.step(self)

    matches = {}
    model = model_loss.Model("improved")
    world = Trial(quarter, model)
    stats = collections.Counter()
    base = {row["package"] for row in quarter["days"][0]["releases"]}
    while not world.finished():
        day = world.day
        original = model_loss.planner
        try:
            model_loss.planner = policy
            world.step()
        finally:
            model_loss.planner = original
        if diagnose:
            for (d, a), opened in world.began.items():
                adv = world.advisories[a]
                key = world.key_of(adv)
                cost = world_1.weight(world.criticality(d, day), adv["severity"],
                                      adv["exploited_day"], day, world.due(a, opened, day))
                stats["waves" if adv["package"] not in base else adv["ecosystem"]] += cost
                if adv["exploited_day"] is not None:
                    stats["exploited"] += cost
                if day > world.due(a, opened, day):
                    stats["overdue"] += cost
                if day % 7 in world.deployments[d]["windows"]:
                    stats["window"] += cost
                    if any(world.older(key, world.truth[d][key], v)
                           and not world.covered(key, v, adv["ranges"]) for v in world.targets(key)):
                        stats["window+fix"] += cost
    return world.result.loss, model.slowest, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="6a67ce5")
    parser.add_argument("--seeds", default="301")
    parser.add_argument("--profiles", default="standard,shared,staggered")
    parser.add_argument("--sim", default=str(model_loss.DEFAULT_SIM))
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--largest", action="store_true")
    parser.add_argument("--only", choices=["reference", "candidate"])
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import world_3

    policies = []
    if args.only != "candidate":
        policies.append(("reference", load_reference(args.ref)))
    if args.only != "reference":
        policies.append(("candidate", planner))

    def change(values):
        if len(values) == 1 or not values[0]:
            return ""
        return f"{100*(values[1]/values[0]-1):+.2f}%"

    print("profile seed", *(p[0] for p in policies), "change last-policy-peak")
    for profile in args.profiles.split(","):
        sizes = world_3.largest(profile) if args.largest else {}
        results = []
        for seed in model_loss.seeds(args.seeds):
            quarter = world_3.make_quarter(seed, profile=profile, **sizes)
            losses = []
            for name, policy in policies:
                loss, slowest, stats = trial(quarter, policy, args.diagnose)
                losses.append(loss)
                if args.diagnose:
                    print(profile, seed, name,
                          {k: round(v*100/loss, 1) for k, v in stats.items()}, flush=True)
            results.append(losses)
            print(profile, seed, *losses, change(losses),
                  f"{slowest*1000:.1f}ms", flush=True)
        means = [statistics.mean(column) for column in zip(*results)]
        print(profile, "mean", *means, change(means), flush=True)


if __name__ == "__main__":
    main()

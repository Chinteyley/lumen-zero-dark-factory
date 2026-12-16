"""Single-process policy experiment on Stage 4 quarters.

Run the simulator's plan checks and loss accounting for every day. Skip the
display comparisons and end-of-day history copies (covered by HTTP tests).
Cache advisory matches per release until a publication, amendment or withdrawal.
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

VARIANTS = ("checkout", "horizon14", "shared75", "group", "likelihood50", "likelihood10")


def load_reference(rev, variant=None):
    """Reproduce one change to a trusted Git revision without editing the checkout."""
    source = subprocess.check_output(
        ["git", "show", rev + ":stage-4/app/planner.py"], cwd=Path(__file__).parent, text=True)
    if variant in ("shared75", "group"):
        # The original shared discount was an inline integer division.
        if source.count("gain //= 2") != 1:
            raise ValueError("This revision lacks the original shared discount")
        expression = ("gain = gain * 3 // 4" if variant == "shared75" else
                      "gain = gain * len(group) // (len(group) + 2)")
        source = source.replace("gain //= 2", expression)
    mod = types.ModuleType("reference")
    exec(compile(source, rev + "/planner.py", "exec"), mod.__dict__)
    if variant == "horizon14":
        mod.HORIZON = 14
    if variant in ("likelihood50", "likelihood10"):
        mod.LIKELIHOOD_PERCENT = int(variant.removeprefix("likelihood"))
    return mod


def trial(quarter, policy, diagnose=False, *, model=None):
    import world_4

    class Trial(world_4.World):
        def retell(self, advisory, told=False):
            # A new publication also changes the by_package count immediately,
            # before World.retell is called. Drop stale revisions before retelling.
            matches.pop(self.key_of(advisory), None)
            return super().retell(advisory, told)

        def rows_at(self, day):
            return []  # No historical read audit in a policy trial.

        def holding(self, deployment_id, packages):
            held = {}
            for p, v in (packages or {}).items():
                versions = matches.setdefault(p, {})
                key = v, len(self.by_package.get(p, ()))
                if key not in versions:
                    versions[key] = super().holding(deployment_id, {p: v})
                held.update(versions[key])
            return held

        def compare(self):
            pass  # No read-side benchmarking in this experiment.

    matches = {}
    if model is None:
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
                if world.until(d, a, day) is not None:
                    continue
                adv = world.advisories[a]
                key = world.key_of(adv)
                cost = world_4.weight(world.criticality(d, day), adv["severity"],
                                      world.exploited_day(a, True), day, world.due(a, opened, day))
                stats["waves" if adv["package"] not in base else adv["ecosystem"]] += cost
                if world.exploited_day(a, True) is not None and world.exploited_day(a, True) <= day:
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
    parser.add_argument("--ref", default="3fb5c59")
    parser.add_argument("--variant", choices=VARIANTS, default="checkout",
                        help="compare the checkout or one experimental change to --ref")
    parser.add_argument("--seeds", default="301")
    parser.add_argument("--profiles", default="standard,shared,staggered,interrupted")
    parser.add_argument("--sim", default=str(model_loss.DEFAULT_SIM))
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--largest", action="store_true")
    parser.add_argument("--only", choices=["reference", "candidate"])
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import world_4

    policies = []
    if args.only != "candidate":
        policies.append(("reference", load_reference(args.ref)))
    if args.only != "reference":
        candidate = planner if args.variant == "checkout" else load_reference(args.ref, args.variant)
        policies.append((args.variant, candidate))

    def change(values):
        if len(values) == 1 or not values[0]:
            return ""
        return f"{100*(values[1]/values[0]-1):+.2f}%"

    print("profile seed", *(p[0] for p in policies), "change last-policy-peak")
    for profile in args.profiles.split(","):
        sizes = world_4.largest(profile) if args.largest else {}
        results = []
        for seed in model_loss.seeds(args.seeds):
            quarter = world_4.make_quarter(seed, profile=profile, **sizes)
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

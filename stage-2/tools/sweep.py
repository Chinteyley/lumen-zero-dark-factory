"""Compare improved-policy variants on many seeds in the in-process model (tools/model_loss.py).

    python stage-2/tools/sweep.py --seeds 1-8 --variants "H=1" "H=30" "H=30,GAP=1"

A variant sets planner module parameters: SUM (AGGREGATE), H (HORIZON), GAP (GAP_POWER),
B (percentage points per extra day until the next window), E (likelihood percentage).
S scales shared slot scores as a percentage. The reference column is the starting policy (spec §14). Prints per-seed loss, mean and change.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import model_loss  # noqa: E402  pylint: disable=wrong-import-position

NAMES = {"SUM": "AGGREGATE", "H": "HORIZON", "GAP": "GAP_POWER", "B": "GAP_BONUS",
         "E": "LIKELIHOOD_PERCENT"}


def parse(variant: str) -> dict:
    if variant == "starting":
        return {}
    out = {}
    for part in filter(None, variant.split(",")):
        k, val = part.split("=")
        if k == "LIK":  # original all-or-none switch
            k, val = "E", str(100 * int(val))
        if k not in NAMES and k != "S":
            raise ValueError(f"unknown parameter {k}")
        out[NAMES.get(k, k)] = int(val)
    return out


def run(job):
    seed, variant, size, sim, audit = job
    sys.path.insert(0, sim)
    import world_2  # pylint: disable=import-outside-toplevel
    from app import planner  # pylint: disable=import-outside-toplevel
    # worker processes are reused: restore every parameter before applying this variant
    defaults = getattr(planner, "_sweep_defaults", None)
    if defaults is None:
        defaults = planner._sweep_defaults = {k: getattr(planner, k) for k in NAMES.values()
                                              if hasattr(planner, k)}
    for k, val in defaults.items():
        setattr(planner, k, val)
    params = parse(variant)
    factor = params.pop("S", None)
    for k, val in params.items():
        setattr(planner, k, val)
    if factor is not None:
        # Sensitivity experiment. Only change the relative value of shared slots.
        original = planner.allocate

        def scaled(slots, ranked):
            return original(slots, [(cost * (100 if p[0] == "plain" else factor), d, p, v)
                                    for cost, d, p, v in ranked])

        planner.allocate = scaled
    sizes = world_2.largest() if size == "largest" else {}
    model = model_loss.Model("starting" if variant == "starting" else "improved")
    world = world_2.World(world_2.make_quarter(seed, **sizes), model, 2)
    world.play()
    if audit:
        world_2.audit(world)
    if factor is not None:
        planner.allocate = original
    return seed, variant, world.result.loss, model.slowest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="1-8")
    parser.add_argument("--variants", nargs="+", default=["SUM=1"])
    parser.add_argument("--size", choices=("sample", "largest"), default="sample")
    parser.add_argument("--sim", default=str(model_loss.DEFAULT_SIM))
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = parser.parse_args()
    seeds = model_loss.seeds(args.seeds)
    variants = ["starting", *args.variants]
    jobs = [(s, v, args.size, args.sim, args.audit) for s in seeds for v in variants]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, jobs))
    loss = {(s, v): l for s, v, l, _ in results}
    slowest = max(t for *_, t in results)
    width = max(12, *(len(v) for v in variants))
    print("seed " + " ".join(f"{v:>{width}}" for v in variants))
    for s in seeds:
        print(f"{s:>4} " + " ".join(f"{loss[(s, v)]:>{width}}" for v in variants))
    means = {v: statistics.mean(loss[(s, v)] for s in seeds) for v in variants}
    print("mean " + " ".join(f"{means[v]:>{width}.0f}" for v in variants))
    print("vs   " + " ".join(f"{100 * (means[v] / means['starting'] - 1):>+{width}.1f}%"
                             for v in variants))
    worst = {v: max(loss[(s, v)] / loss[(s, 'starting')] for s in seeds) for v in variants}
    print("worst" + " ".join(f"{100 * (worst[v] - 1):>+{width}.1f}%" for v in variants))
    print(f"slowest plan {slowest * 1000:.1f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())

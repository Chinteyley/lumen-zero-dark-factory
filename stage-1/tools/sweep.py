"""Compare improved-policy variants on many seeds in the in-process model (tools/model_loss.py).

    python stage-1/tools/sweep.py --seeds 1-8 --variants "H=1" "H=30" "H=30,GAP=1"

A variant sets planner module parameters: H (HORIZON), GAP (GAP_POWER), NEWEST (0/1). The
reference column is the starting policy (spec §14). Prints per-seed loss, mean and change.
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

NAMES = {"H": "HORIZON", "GAP": "GAP_POWER", "NEWEST": "PREFER_NEWEST", "LIK": "USE_LIKELIHOOD"}


def parse(variant: str) -> dict:
    if variant == "starting":
        return {}
    out = {}
    for part in filter(None, variant.split(",")):
        k, val = part.split("=")
        out[NAMES.get(k, k)] = float(val) if "." in val else int(val)
    return out


def run(job):
    seed, variant, size, sim, audit = job
    sys.path.insert(0, sim)
    import world_1  # pylint: disable=import-outside-toplevel
    from app import planner  # pylint: disable=import-outside-toplevel
    # worker processes are reused: restore every parameter before applying this variant
    defaults = getattr(planner, "_sweep_defaults", None)
    if defaults is None:
        defaults = planner._sweep_defaults = {k: getattr(planner, k) for k in NAMES.values()
                                              if hasattr(planner, k)}
    for k, val in defaults.items():
        setattr(planner, k, val)
    for k, val in parse(variant).items():
        setattr(planner, k, val)
    sizes = world_1.largest() if size == "largest" else {}
    model = model_loss.Model("starting" if variant == "starting" else "improved")
    world = world_1.World(world_1.make_quarter(seed, **sizes), model, 1)
    world.play()
    if audit:
        world_1.audit(world)
    return seed, variant, world.result.loss, model.slowest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="1-8")
    parser.add_argument("--variants", nargs="+", default=["H=30"])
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

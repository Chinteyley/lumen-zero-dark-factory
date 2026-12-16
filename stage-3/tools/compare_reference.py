"""Play world_2 quarters in the in-process model and check, on every day, that app/planner.py
plans exactly as the brute-force reference (tests/planner/reference_planner.py) for both
policies. The quarter follows the current planner's plans.

    python stage-2/tools/compare_reference.py --seeds 101-110
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

STAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(STAGE), str(STAGE / "tools"), str(STAGE / "tests" / "planner")]

import model_loss  # noqa: E402  pylint: disable=wrong-import-position
import reference_planner  # noqa: E402  pylint: disable=wrong-import-position
from app import planner  # noqa: E402  pylint: disable=wrong-import-position


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="101-110")
    parser.add_argument("--sim", default=str(model_loss.DEFAULT_SIM))
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import world_2  # pylint: disable=import-outside-toplevel

    current = planner.make_plan
    stats = {"plans": 0, "new": 0.0, "ref": 0.0}

    def checked(day, slots, *state):
        started = time.perf_counter()
        mine = current(day, slots, *state)
        stats["new"] += time.perf_counter() - started
        started = time.perf_counter()
        ref = reference_planner.make_plan(day, slots, *state[:4])
        stats["ref"] += time.perf_counter() - started
        if mine != ref:
            raise SystemExit(f"day {day}: plans differ\n mine {mine}\n ref  {ref}")
        stats["plans"] += 1
        return mine

    planner.make_plan = checked
    for seed in model_loss.seeds(args.seeds):
        losses = []
        for policy in ("starting", "improved"):
            world = world_2.World(world_2.make_quarter(seed), model_loss.Model(policy), 2)
            world.play()
            losses.append(world.result.loss)
        print(f"seed {seed}: identical plans; loss starting {losses[0]}, improved {losses[1]}",
              flush=True)
    print(f"{stats['plans']} plans identical; planner time {stats['new']:.2f} s, "
          f"reference {stats['ref']:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

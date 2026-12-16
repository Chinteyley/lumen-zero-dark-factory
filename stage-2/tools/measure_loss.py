"""Measure the quarter's loss (spec §11) of the improved planner against the starting policy.

Plays world_1 quarters (one per seed) against two running services: one started with
PLANNER_POLICY=starting (the reference, spec §14) and one with the default policy. For each seed
it prints both losses, held.quarter_score(mine, start) and whether world_1.audit passed, then the
mean. A quarter where the service breaks a rule, answers late or misreports is shown as BROKE.

    # build the image and start both containers itself, then measure seeds 1..5:
    python stage-1/tools/measure_loss.py --docker --seeds 1-5

    # or against services you started yourself:
    python stage-1/tools/measure_loss.py --start-url http://127.0.0.1:18081 \
        --mine-url http://127.0.0.1:18082 --seeds 1-5

Run it with an interpreter that has httpx (the harness venv:
/Users/Shared/dark-factory/starfield-buildathon-2026/.venv/bin/python).
"""
from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

STAGE = Path(__file__).resolve().parents[1]
DEFAULT_SIM = Path("/Users/Shared/dark-factory/starfield-buildathon-2026/challenges/exposure/test")


def seeds(text: str) -> list[int]:
    out = []
    for part in text.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += range(int(a), int(b) + 1)
        else:
            out.append(int(part))
    return out


def wait_healthy(url: str, limit: float = 60) -> None:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise SystemExit(f"{url} not healthy within {limit:g} s")


def start_containers(tag: str, ports: tuple[int, int]) -> list[str]:
    subprocess.run(["docker", "build", "-q", "-t", tag, str(STAGE)], check=True,
                   stdout=subprocess.DEVNULL)
    names = []
    for policy, port in zip(("starting", "improved"), ports):
        name = f"{tag}-{policy}-{port}"
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
        subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--cpus", "2",
                        "--memory", "3g", "-e", f"PORT={port}",
                        "-e", f"PLANNER_POLICY={policy}", "-p", f"127.0.0.1:{port}:{port}", tag],
                       check=True, stdout=subprocess.DEVNULL)
        names.append(name)
    return names


def play(world_1, url: str, quarter: dict) -> tuple[int | None, str]:
    service = world_1.Http(url)
    try:
        world = world_1.World(quarter, service, 1)
        world.play()
        world_1.audit(world)
        return world.result.loss, f"clean, slowest {service.slowest:.3f}s"
    except Exception as error:  # pylint: disable=broad-exception-caught
        return None, f"BROKE {type(error).__name__}: {error}"[:300]
    finally:
        service.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--start-url", default="http://127.0.0.1:18081")
    parser.add_argument("--mine-url", default="http://127.0.0.1:18082")
    parser.add_argument("--seeds", default="1-5", help="e.g. 1-5 or 3,7,11")
    parser.add_argument("--size", choices=("sample", "largest"), default="sample",
                        help="sample: make_quarter defaults; largest: spec §2 data volume")
    parser.add_argument("--sim", default=str(DEFAULT_SIM), help="folder of world_1.py, held.py")
    parser.add_argument("--docker", action="store_true",
                        help="build stage-1 and start both containers (removed afterwards)")
    parser.add_argument("--tag", default="exposure-s1-measure")
    args = parser.parse_args()

    sys.path.insert(0, args.sim)
    import held      # pylint: disable=import-outside-toplevel
    import world_1   # pylint: disable=import-outside-toplevel

    names = []
    if args.docker:
        names = start_containers(args.tag, (18081, 18082))
        args.start_url, args.mine_url = "http://127.0.0.1:18081", "http://127.0.0.1:18082"
    try:
        for url in (args.start_url, args.mine_url):
            wait_healthy(url)
        sizes = world_1.largest() if args.size == "largest" else {}
        rows = []
        print(f"{'seed':>5} {'start loss':>12} {'mine loss':>12} {'vs start':>9} "
              f"{'score':>6}  audit (start | mine)", flush=True)
        for seed in seeds(args.seeds):
            quarter = world_1.make_quarter(seed, **sizes)
            start, start_note = play(world_1, args.start_url, quarter)
            mine, mine_note = play(world_1, args.mine_url, quarter)
            score = held.quarter_score(mine, start) if None not in (start, mine) else 0.0
            rel = f"{100 * (mine - start) / start:+.1f}%" if None not in (start, mine) \
                and start else "n/a"
            rows.append((seed, start, mine, score))
            print(f"{seed:>5} {start!s:>12} {mine!s:>12} {rel:>9} {score:>6}  "
                  f"{start_note} | {mine_note}", flush=True)
        ok = [r for r in rows if None not in (r[1], r[2])]
        if ok:
            print(f"{'mean':>5} {statistics.mean(r[1] for r in ok):>12.0f} "
                  f"{statistics.mean(r[2] for r in ok):>12.0f} "
                  f"{100 * (sum(r[2] for r in ok) / sum(r[1] for r in ok) - 1):>+8.1f}% "
                  f"{statistics.mean(r[3] for r in rows):>6.1f}")
        return 0 if len(ok) == len(rows) else 1
    finally:
        for name in names:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


if __name__ == "__main__":
    sys.exit(main())

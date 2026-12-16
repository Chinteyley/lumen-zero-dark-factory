"""The judges' stage-3 simulator over HTTP (L477, L476, L420-L423, L430-L441): every profile
of `world_3.make_quarter` is played against the service, which must pass every daily check
(rules 3 and 4, records, replays) and `world_3.audit(world, days="all")` (exposures with
`via`, summaries, deployments, and every read of the past).

ACCEPT_WORLD=0 skips these runs; WORLD_SEEDS="1 2" picks the seeds (default "1").
With STARTING_URL (run.sh ACCEPT_COMPARE=1: the same image with PLANNER_POLICY=starting),
the default policy's loss must be lower than the starting policy's (L476)."""
from __future__ import annotations

import os
import sys

import pytest

import helpers as h

WORLD_DIR = os.environ.get(
    "WORLD_DIR", "/Users/Shared/dark-factory/starfield-buildathon-2026/challenges/exposure/test")
sys.path.insert(0, WORLD_DIR)
world_3 = pytest.importorskip("world_3")

SEEDS = [int(s) for s in os.environ.get("WORLD_SEEDS", "1").split()]
STARTING_URL = os.environ.get("STARTING_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(os.environ.get("ACCEPT_WORLD", "1") != "1",
                                reason="ACCEPT_WORLD=0")


def play(url, seed, profile):
    quarter = world_3.make_quarter(seed, profile=profile)
    service = world_3.Http(url)
    try:
        world = world_3.World(quarter, service, 3)
        result = world.play()
        world_3.audit(world, days="all")
        return result, service.slowest
    finally:
        service.close()


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("profile", world_3.PROFILES)
def test_world3_play_and_audit(seed, profile):                         # L477, L420-L423
    result, slowest = play(h.BASE_URL, seed, profile)
    print(f"world_3 seed {seed} {profile}: loss {result.loss} days {result.days} "
          f"slowest {slowest:.3f}s")
    assert result.days == 90


@pytest.mark.skipif(not STARTING_URL, reason="STARTING_URL not set (ACCEPT_COMPARE=1)")
@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("profile", world_3.PROFILES)
def test_world3_default_beats_starting(seed, profile):                 # L476
    best, _ = play(h.BASE_URL, seed, profile)
    base, _ = play(STARTING_URL, seed, profile)
    print(f"world_3 seed {seed} {profile}: default {best.loss} starting {base.loss}")
    assert best.loss < base.loss

"""The judges' stage-4 simulator over HTTP (L581, L582, L575, L569): every profile of
`world_4.make_quarter` (standard, shared, staggered, interrupted) is played against the
service, which must pass every daily check and `world_4.audit(world, days="all")`: every
record incl. `accepted_until`, summaries, deployments, every read of the past, and every
(known, as_of) read kept before later requests arrived.

ACCEPT_WORLD=0 skips these runs; WORLD_SEEDS="1 2" picks the seeds (default "1").
With STARTING_URL (run.sh ACCEPT_COMPARE=1: the same image with PLANNER_POLICY=starting),
the default policy's loss must be lower than the starting policy's on every profile (L581)."""
from __future__ import annotations

import os
import sys

import pytest

import helpers as h

WORLD_DIR = os.environ.get(
    "WORLD_DIR", "/Users/Shared/dark-factory/starfield-buildathon-2026/challenges/exposure/test")
sys.path.insert(0, WORLD_DIR)
world_4 = pytest.importorskip("world_4")

SEEDS = [int(s) for s in os.environ.get("WORLD_SEEDS", "1").split()]
STARTING_URL = os.environ.get("STARTING_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(os.environ.get("ACCEPT_WORLD", "1") != "1",
                                reason="ACCEPT_WORLD=0")


def test_world4_has_the_four_profiles():                                # L581
    assert tuple(world_4.PROFILES) == ("standard", "shared", "staggered", "interrupted")


def play(url, seed, profile):
    quarter = world_4.make_quarter(seed, profile=profile)
    service = world_4.Http(url)
    try:
        world = world_4.World(quarter, service, 4)
        result = world.play()
        world_4.audit(world, days="all")
        return result, service.slowest
    finally:
        service.close()


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("profile", ["standard", "shared", "staggered", "interrupted"])
def test_world4_play_and_audit(seed, profile):                         # L582, L581, L575
    result, slowest = play(h.BASE_URL, seed, profile)
    print(f"world_4 seed {seed} {profile}: loss {result.loss} days {result.days} "
          f"slowest {slowest:.3f}s")
    assert result.days == 90
    assert slowest < 1.0, f"L027/L581: slowest request {slowest:.3f}s"


@pytest.mark.skipif(not STARTING_URL, reason="STARTING_URL not set (ACCEPT_COMPARE=1)")
@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("profile", ["standard", "shared", "staggered", "interrupted"])
def test_world4_default_beats_starting(seed, profile):                 # L581, L569
    best, _ = play(h.BASE_URL, seed, profile)
    base, _ = play(STARTING_URL, seed, profile)
    print(f"world_4 seed {seed} {profile}: default {best.loss} starting {base.loss}")
    assert best.loss < base.loss

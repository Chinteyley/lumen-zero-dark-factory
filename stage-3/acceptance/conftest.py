"""Fixtures for the Stage 3 acceptance suite (stage 1 and 2 tests carried). Run with BASE_URL pointing at the service."""
from __future__ import annotations

import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.dirname(__file__))

import helpers as h  # noqa: E402


def pytest_sessionstart(session):
    if session.config.option.collectonly:
        return
    try:
        r = httpx.get(f"{h.BASE_URL}/health", timeout=5)
    except httpx.HTTPError as exc:
        pytest.exit(f"service not reachable at {h.BASE_URL}: {exc}", returncode=3)
    if r.status_code != 200:
        pytest.exit(f"/health answered {r.status_code}", returncode=3)


@pytest.fixture
def w():
    world = h.World()
    yield world
    world.close()


@pytest.fixture
def needs_restart():
    if not h.RESTART_CMD:
        pytest.skip("RESTART_CMD not set (run through run.sh for container checks)")

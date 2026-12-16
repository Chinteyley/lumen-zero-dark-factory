"""Manual HTTP integration check with the stage 4 simulator on PYTHONPATH.

From stage-4 run `PYTHONPATH=/path/to/exposure/test python tests/quarter_audit.py`.
The child service uses an isolated temporary log and a loopback port.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import world_4

ROOT = Path(__file__).resolve().parents[1]


def start(directory, port):
    process = subprocess.Popen([sys.executable, "-m", "app"], cwd=ROOT,
                               env=dict(os.environ, PORT=str(port), DATA_DIR=directory))
    started = time.monotonic()
    while process.poll() is None and time.monotonic() - started < 60:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as reply:
                if reply.status == 200:
                    return process, time.monotonic() - started
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.025)
    process.kill()
    process.wait()
    raise RuntimeError("service failed to start")


def check(seed, profile, full):
    with tempfile.TemporaryDirectory() as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process, _ = start(directory, port)
        client = world_4.Http(f"http://127.0.0.1:{port}")
        try:
            size = dict(deployments=300, teams=20, packages=100, advisories=600,
                        days=180) if full else {}
            quarter = world_4.make_quarter(seed, profile=profile, **size)
            world = world_4.World(quarter, client)
            for _ in range(len(quarter["days"]) // 2):
                world.step()
            before = client.get("/_test/export", quarter["reset"]["ops_token"])
            process.kill()
            process.wait()
            process, elapsed = start(directory, port)
            client.reconnect()
            assert before == client.get("/_test/export", quarter["reset"]["ops_token"])
            world.play()
            world_4.audit(world)
            assert client.slowest < 1, client.slowest
            print(f"{profile} seed={seed} days={len(quarter['days'])} play+audit OK"
                  f" calls={client.calls} slowest={client.slowest:.3f}s"
                  f" SIGKILL+restart={elapsed:.3f}s export identical", flush=True)
        finally:
            client.close()
            process.kill()
            process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=411)
    parser.add_argument("--profile", choices=world_4.PROFILES)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    for name in [args.profile] if args.profile else world_4.PROFILES:
        check(args.seed, name, args.full)

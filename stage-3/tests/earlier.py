"""Play requests against an earlier stage's service (`stage-1/` or `stage-2/` of this
repository) in a child process, and return its answers and its export, so that the stage 3
import is tested against documents those services really produce."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, sys
from app.service import Raw, Service
calls, data = json.load(sys.stdin), sys.argv[1]
service, replies = Service(data), []
for method, path, token, body, key in calls:
    raw = b"" if body is None else json.dumps(body).encode()
    status, answer = service.handle(method, path, "", None if token is None else
                                    "Bearer " + token, [] if key is None else [key], raw)
    if isinstance(answer, Raw):
        replies.append([status, answer.data.decode()])
    else:
        replies.append([status, None if answer is None else
                        json.dumps(answer, separators=(",", ":"))])
print(json.dumps(replies))
"""


def available(stage):
    """Whether the earlier stage's service is in this repository."""
    return (ROOT / f"stage-{stage}" / "app" / "service.py").exists()


def play(stage, calls, data_dir):
    """Run `calls` ([method, path, token, body, key]) on a fresh stage-`stage` service.
    Returns the list of (status, wire text) answers, as the server would send them."""
    done = subprocess.run([sys.executable, "-c", _SCRIPT, str(data_dir)],
                          input=json.dumps(calls), capture_output=True, text=True,
                          cwd=ROOT / f"stage-{stage}", check=True, timeout=120)
    return [tuple(reply) for reply in json.loads(done.stdout)]

#!/usr/bin/env bash
# Build stage-1 from a checkout, start it under the spec's limits, run the acceptance suite.
#   stage-1/acceptance/run.sh <repo-root> [pytest args...]
# Env: ACCEPT_VOLUME=1 adds the full-volume latency run; ACCEPT_DENSE=1 the dense plan timing;
#      DOCKER_ENV=NAME=value passes one env var to the container (e.g. PLANNER_POLICY=starting);
#      EXTRA_CMD runs after pytest with BASE_URL set; KEEP=1 leaves the container up.
# The container is restarted with SIGKILL for durability checks (RESTART_CMD).
set -euo pipefail
REPO=$(cd "${1:?usage: run.sh <repo-root> [pytest args]}" && pwd); shift || true
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-/Users/Shared/dark-factory/starfield-buildathon-2026/.venv/bin/python}
TAG=accept-s1-$$
NAME=accept-s1-$$
PORT=${PORT:-$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')}
CTX="$REPO/stage-1"
[ -f "$CTX/Dockerfile" ] || CTX="$REPO"
echo "== docker build $CTX"
docker build -q -t "$TAG" "$CTX" >/dev/null
cleanup() { if [ "${KEEP:-0}" != 1 ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; docker rmi -f "$TAG" >/dev/null 2>&1 || true; fi; }
trap cleanup EXIT
echo "== docker run $NAME on 127.0.0.1:$PORT"
docker run -d --name "$NAME" --cpus 2 --memory 3g -e PORT=8080 ${DOCKER_ENV:+-e "$DOCKER_ENV"} -p "127.0.0.1:$PORT:8080" "$TAG" >/dev/null
START=$(date +%s)
until curl -fs "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; do
  if [ $(( $(date +%s) - START )) -gt 60 ]; then echo "L024: no healthy /health in 60 s"; docker logs --tail 50 "$NAME"; exit 1; fi
  sleep 0.2
done
echo "== healthy after $(( $(date +%s) - START )) s"
export BASE_URL="http://127.0.0.1:$PORT"
export RESTART_CMD="docker restart --signal KILL $NAME"
cd "$HERE"
rc=0
"$PY" -m pytest -p no:randomly "$@" || rc=$?
if [ -n "${EXTRA_CMD:-}" ]; then
  echo "== extra: $EXTRA_CMD"
  (cd "$REPO" && eval "$EXTRA_CMD") || rc=$?
fi
exit $rc

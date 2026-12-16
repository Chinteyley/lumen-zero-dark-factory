#!/usr/bin/env bash
# Build stage-4 from a checkout, start it under the spec's limits, run the acceptance suite.
#   stage-4/acceptance/run.sh <repo-root> [pytest args...]
# Env: ACCEPT_VOLUME=1 adds the full-volume latency run; ACCEPT_DENSE=1 the dense plan timing;
#      DOCKER_ENV=NAME=value passes one env var to the container; DOCKER_ENV=PLANNER_POLICY=starting
#      also sets ACCEPT_STARTING=1 (every plan must equal the starting policy exactly);
#      ACCEPT_STAGE1=0 skips building/starting <repo>/stage-1 for the stage-1 import tests;
#      ACCEPT_STAGE2=0 skips building/starting <repo>/stage-2 for the stage-2 import tests (L450-L454);
#      ACCEPT_STAGE3=0 skips building/starting <repo>/stage-3 for the stage-3 import tests (L590-L594);
#      ACCEPT_COMPARE=1 also starts <repo>/stage-4 with PLANNER_POLICY=starting (STARTING_URL) for
#      the L476/L581 loss comparisons; ACCEPT_WORLD=0 skips the world_3/world_4 play+audit runs,
#      WORLD_SEEDS="1 2" picks their seeds;
#      EXTRA_CMD runs after pytest with BASE_URL set; KEEP=1 leaves the containers up.
# The container is restarted with SIGKILL for durability checks (RESTART_CMD).
set -euo pipefail
REPO=$(cd "${1:?usage: run.sh <repo-root> [pytest args]}" && pwd); shift || true
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-/Users/Shared/dark-factory/starfield-buildathon-2026/.venv/bin/python}
TAG=accept-s4-$$
NAME=accept-s4-$$
TAG1=accept-s4-s1-$$
NAME1=accept-s4-s1-$$
TAG2=accept-s4-s2-$$
NAME2=accept-s4-s2-$$
TAG3=accept-s4-s3-$$
NAME3=accept-s4-s3-$$
NAMEP=accept-s4-start-$$
freeport() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
PORT=${PORT:-$(freeport)}
CTX="$REPO/stage-4"
cleanup() {
  if [ "${KEEP:-0}" != 1 ]; then
    docker rm -f "$NAME" "$NAME1" "$NAME2" "$NAME3" "$NAMEP" >/dev/null 2>&1 || true
    docker rmi -f "$TAG" "$TAG1" "$TAG2" "$TAG3" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
wait_healthy() {
  local port=$1 name=$2 start
  start=$(date +%s)
  until curl -fs "http://127.0.0.1:$port/health" >/dev/null 2>&1; do
    if [ $(( $(date +%s) - start )) -gt 60 ]; then echo "L024: $name no healthy /health in 60 s"; docker logs --tail 50 "$name"; exit 1; fi
    sleep 0.2
  done
  echo "== $name healthy after $(( $(date +%s) - start )) s"
}
echo "== docker build $CTX"
docker build -q -t "$TAG" "$CTX" >/dev/null
echo "== docker run $NAME on 127.0.0.1:$PORT ${DOCKER_ENV:-}"
docker run -d --name "$NAME" --cpus 2 --memory 3g -e PORT=8080 ${DOCKER_ENV:+-e "$DOCKER_ENV"} -p "127.0.0.1:$PORT:8080" "$TAG" >/dev/null
wait_healthy "$PORT" "$NAME"
if [ "${ACCEPT_STAGE1:-1}" = 1 ]; then
  PORT1=$(freeport)
  echo "== docker build $REPO/stage-1 (stage-1 exporter for L280-L282)"
  docker build -q -t "$TAG1" "$REPO/stage-1" >/dev/null
  docker run -d --name "$NAME1" --cpus 1 --memory 1g -e PORT=8080 -p "127.0.0.1:$PORT1:8080" "$TAG1" >/dev/null
  wait_healthy "$PORT1" "$NAME1"
  export STAGE1_URL="http://127.0.0.1:$PORT1"
fi
if [ "${ACCEPT_STAGE2:-1}" = 1 ]; then
  PORT2=$(freeport)
  echo "== docker build $REPO/stage-2 (stage-2 exporter for L450-L454)"
  docker build -q -t "$TAG2" "$REPO/stage-2" >/dev/null
  docker run -d --name "$NAME2" --cpus 1 --memory 1g -e PORT=8080 -p "127.0.0.1:$PORT2:8080" "$TAG2" >/dev/null
  wait_healthy "$PORT2" "$NAME2"
  export STAGE2_URL="http://127.0.0.1:$PORT2"
fi
if [ "${ACCEPT_STAGE3:-1}" = 1 ]; then
  PORT3=$(freeport)
  echo "== docker build $REPO/stage-3 (stage-3 exporter for L590-L594)"
  docker build -q -t "$TAG3" "$REPO/stage-3" >/dev/null
  docker run -d --name "$NAME3" --cpus 1 --memory 1g -e PORT=8080 -p "127.0.0.1:$PORT3:8080" "$TAG3" >/dev/null
  wait_healthy "$PORT3" "$NAME3"
  export STAGE3_URL="http://127.0.0.1:$PORT3"
fi
if [ "${ACCEPT_COMPARE:-0}" = 1 ]; then
  PORTP=$(freeport)
  docker run -d --name "$NAMEP" --cpus 2 --memory 3g -e PORT=8080 -e PLANNER_POLICY=starting -p "127.0.0.1:$PORTP:8080" "$TAG" >/dev/null
  wait_healthy "$PORTP" "$NAMEP"
  export STARTING_URL="http://127.0.0.1:$PORTP"
fi
case "${DOCKER_ENV:-}" in PLANNER_POLICY=starting) export ACCEPT_STARTING=1 ;; esac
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

#!/usr/bin/env bash
# Runs `docker compose` for the shared infrastructure stack against a Docker
# daemon that is actually up. The current Docker context is used when it
# answers; otherwise the first context that answers; otherwise the rootless
# user daemon is started when this machine has one.
set -euo pipefail
cd "$(dirname "$0")/.."

docker_up() { docker ${1:+--context "$1"} info >/dev/null 2>&1; }

# A DOCKER_HOST that points at a socket nobody answers on (a common shell
# default, e.g. /var/run/docker.sock while Docker runs rootless) overrides
# every context. Ignore it and fall back to the contexts below.
if [ -n "${DOCKER_HOST:-}" ] && ! docker_up ""; then
  echo "DOCKER_HOST=$DOCKER_HOST does not answer; ignoring it and using a Docker context that does." >&2
  unset DOCKER_HOST
fi

pick_context() {
  if docker_up ""; then return 0; fi
  local ctx
  for ctx in $(docker context ls --format '{{.Name}}' 2>/dev/null); do
    if docker_up "$ctx"; then export DOCKER_CONTEXT="$ctx"; return 0; fi
  done
  return 1
}

if ! pick_context; then
  if systemctl --user cat docker.service >/dev/null 2>&1; then
    echo "No Docker daemon is running; starting the rootless user daemon." >&2
    systemctl --user start docker.service
    for _ in $(seq 1 30); do
      if pick_context; then break; fi
      sleep 1
    done
  fi
fi

if ! pick_context; then
  echo "No Docker daemon is reachable. Start Docker, then run this again." >&2
  exit 1
fi

exec docker compose "$@"

#!/bin/sh
# Runs on the server: switch the stack to the given image tag, wait until every service is
# healthy, and go back to the previous tag if it is not.
#
#   deploy.sh <image-tag>
#
# With GHCR_USER set, a registry token is read from stdin (so it never appears in argv).
set -eu

TAG="${1:?usage: deploy.sh <image-tag>}"
cd "$(dirname "$0")"

EDGE_SITES="${EDGE_SITES:-/opt/caddy-sites}"
EDGE_CADDY="${EDGE_CADDY:-careerai-caddy-1}"

compose() { docker compose -f docker-compose.prod.yml "$@"; }

if [ -n "${GHCR_USER:-}" ]; then
  docker login ghcr.io -u "$GHCR_USER" --password-stdin
  trap 'docker logout ghcr.io >/dev/null 2>&1 || true' EXIT
fi

PREVIOUS="$(cat .release 2>/dev/null || true)"

up() {
  IMAGE_TAG="$1" compose pull --quiet &&
    IMAGE_TAG="$1" compose up -d --wait --wait-timeout 420 --remove-orphans
}

# Publish this site on the edge Caddy (a no-op when the block is unchanged).
publish() {
  domain="$(sed -n 's/^APP_DOMAIN=//p' .env | tail -n 1)"
  [ -n "$domain" ] || { echo "deploy: APP_DOMAIN is not set in .env" >&2; return 1; }
  sed "s/^APP_DOMAIN /$domain /" kith.caddy > "$EDGE_SITES/kith.caddy.tmp"
  if ! cmp -s "$EDGE_SITES/kith.caddy.tmp" "$EDGE_SITES/kith.caddy"; then
    mv "$EDGE_SITES/kith.caddy.tmp" "$EDGE_SITES/kith.caddy"
    docker exec "$EDGE_CADDY" caddy reload --config /etc/caddy/Caddyfile
  else
    rm -f "$EDGE_SITES/kith.caddy.tmp"
  fi
}

if up "$TAG" && publish; then
  echo "$TAG" > .release
  docker image prune -af --filter "until=72h" >/dev/null
  echo "deploy: $TAG is live"
  exit 0
fi

echo "deploy: $TAG did not become healthy" >&2
IMAGE_TAG="$TAG" compose ps >&2 || true
IMAGE_TAG="$TAG" compose logs --tail 80 api worker web >&2 || true

# Database migrations are not reverted; this only puts the previous images back.
if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$TAG" ]; then
  echo "deploy: going back to $PREVIOUS" >&2
  up "$PREVIOUS" >&2 || echo "deploy: rollback to $PREVIOUS also failed" >&2
fi
exit 1

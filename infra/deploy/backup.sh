#!/bin/sh
# Nightly dump of every database (the app's and the spend ledger), kept for 7 days on the
# server's own disk (run from cron). Uploaded files are in the `kith_files` volume and are
# not part of this dump.
set -eu

cd "$(dirname "$0")"
# The compose file needs an image tag even for `exec`; use the running release.
IMAGE_TAG="${IMAGE_TAG:-$(cat .release)}"
export IMAGE_TAG

umask 077
mkdir -p backups
OUT="backups/kith-$(date -u +%Y%m%d-%H%M%S).sql"

# No pipe here: a failed dump must fail the script, not leave an empty archive.
docker compose -f docker-compose.prod.yml exec -T postgres \
  sh -c 'pg_dumpall -U "$POSTGRES_USER"' > "$OUT.tmp"
test -s "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
gzip "$OUT"

find backups -name 'kith-*.sql.gz' -mtime +7 -delete
find backups -name '*.tmp' -mtime +1 -delete
echo "backup: wrote $OUT.gz"

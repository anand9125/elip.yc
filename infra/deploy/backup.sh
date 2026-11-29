#!/bin/sh
# Nightly dump of every database (the app's and the spend ledger), kept for 7 days on the
# server's own disk (run from cron). Uploaded files are in the `kith_files` volume and are
# not part of this dump.
set -eu

cd "$(dirname "$0")"
mkdir -p backups
OUT="backups/kith-$(date -u +%Y%m%d-%H%M%S).sql.gz"

docker compose -f docker-compose.prod.yml exec -T postgres \
  sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > "$OUT.tmp"
mv "$OUT.tmp" "$OUT"
chmod 600 "$OUT"

find backups -name 'kith-*.sql.gz' -mtime +7 -delete
echo "backup: wrote $OUT"

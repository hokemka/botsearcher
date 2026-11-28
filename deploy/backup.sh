#!/bin/sh
set -eu

KEEP="${BACKUP_KEEP:-7}"
INTERVAL="${BACKUP_INTERVAL:-86400}"
TARGET_DIR="/backups"

mkdir -p "$TARGET_DIR"

until pg_isready --quiet; do
  sleep 2
done

while true; do
  STAMP="$(date +%Y-%m-%d_%H-%M)"
  DUMP="$TARGET_DIR/botsearcher_$STAMP.sql"
  if pg_dump --no-owner --no-privileges --file="$DUMP.partial"; then
    mv "$DUMP.partial" "$DUMP"
    gzip -f "$DUMP"
    echo "backup saved: $DUMP.gz"
  else
    rm -f "$DUMP.partial"
    echo "backup failed" >&2
  fi
  ls -1t "$TARGET_DIR"/botsearcher_*.sql.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f
  sleep "$INTERVAL"
done

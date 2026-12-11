#!/usr/bin/env bash
# Restore a backup made by backup.sh.  STOP THE APP FIRST (systemctl stop daily-archive  /  docker compose stop backend).
#   DB_PATH=/var/lib/daily-archive/newspaper.db ./restore.sh /var/backups/daily-archive/newspaper-<stamp>.db.gz
set -euo pipefail
DB_PATH="${DB_PATH:-/var/lib/daily-archive/newspaper.db}"
src="${1:?usage: restore.sh <backup.db.gz>}"
[ -f "$src" ] || { echo "No such backup: $src" >&2; exit 1; }
tmp="$(mktemp --suffix=.db)"; trap 'rm -f "$tmp"' EXIT
case "$src" in *.gz) gunzip -c "$src" > "$tmp" ;; *) cp "$src" "$tmp" ;; esac
python3 - "$tmp" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
ok = c.execute("pragma integrity_check").fetchone()[0]
n = c.execute("select count(*) from articles").fetchone()[0]
if ok != "ok": sys.exit(f"backup is corrupt: {ok}")
print(f"backup verified: {n} articles")
PY
if [ -f "$DB_PATH" ]; then cp -p "$DB_PATH" "$DB_PATH.before-restore.$(date -u +%Y%m%dT%H%M%SZ)"; echo "kept the current database as $DB_PATH.before-restore.*"; fi
rm -f "$DB_PATH-wal" "$DB_PATH-shm"          # stale WAL files must not be replayed onto the restored file
cp "$tmp" "$DB_PATH"
echo "restored to $DB_PATH - start the app again (migrations run automatically at startup)."

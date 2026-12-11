#!/usr/bin/env bash
# Consistent, verified backup of the SQLite database (safe while the app is running: uses SQLite's online backup).
#   DB_PATH=/var/lib/daily-archive/newspaper.db BACKUP_DIR=/var/backups/daily-archive ./backup.sh
# Docker:  docker compose exec backend python -c "..."   - or just run this against the volume path (see docs).
set -euo pipefail
DB_PATH="${DB_PATH:-/var/lib/daily-archive/newspaper.db}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/daily-archive}"
KEEP="${BACKUP_KEEP:-14}"
[ -f "$DB_PATH" ] || { echo "Database not found: $DB_PATH" >&2; exit 1; }
mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="$BACKUP_DIR/newspaper-$stamp.db"

python3 - "$DB_PATH" "$out" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
d = sqlite3.connect(dst)
with d:
    s.backup(d)                      # online, consistent snapshot (includes WAL contents)
check = d.execute("pragma integrity_check").fetchone()[0]
n = d.execute("select count(*) from articles").fetchone()[0]
d.close(); s.close()
if check != "ok":
    print(f"integrity_check failed: {check}", file=sys.stderr); sys.exit(2)
print(f"backup ok: {n} articles")
PY
gzip -f "$out"
# keep the newest $KEEP backups
ls -1t "$BACKUP_DIR"/newspaper-*.db.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | xargs -r rm -f --
echo "wrote $out.gz"

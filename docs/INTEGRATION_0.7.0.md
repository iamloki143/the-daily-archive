# Applying the 0.7.0 update to your existing project

The integration ZIP (`daily-archive-0.7.0-integration.zip`) contains **only files that changed or are new**, at their exact paths relative to your project root
(`the-daily-archive/`). It does **not** contain your `.env`, any database, `node_modules`, `.venv`, caches, backups or secrets, so extracting it cannot overwrite them.
Your database is upgraded in place, additively, the first time the new backend starts.

> **Before you start – two things I noticed in the archive you sent**
> 1. `backend/newspaper.db` itself was **not in the ZIP** – only `newspaper.db-wal`, `newspaper.db-shm` and an older `newspaper.db.backup` (369 articles, 5 Dec). The WAL alone cannot be replayed without the main file. Your live database must be wherever the running backend opens it (`DATABASE_URL`, default `backend/newspaper.db`). **Check that the real file exists before step 1.** Never delete `-wal`/`-shm` files while the app is running.
> 2. `backend/.env` was inside the ZIP and contained a Gemini API key. I did not copy or use it anywhere. Since it has now travelled inside an archive, **rotate that key**.

## 1. Back up (Ubuntu)
```bash
cd ~/the-daily-archive                      # your project root (adjust the path)
# stop the backend first (Ctrl+C in its terminal, or: sudo systemctl stop daily-archive)
STAMP=$(date +%Y%m%d-%H%M%S)
# a) the whole project, minus dependencies:
tar --exclude=node_modules --exclude=.venv --exclude=__pycache__ --exclude=dist \
    -czf ~/daily-archive-project-$STAMP.tar.gz -C .. "$(basename "$PWD")"
# b) a consistent, verified copy of the database (works even with -wal/-shm present):
python3 - <<'PY'
import sqlite3, sys, os, time
src = "backend/newspaper.db"
if not os.path.exists(src): sys.exit("backend/newspaper.db not found - locate your real database first (see DATABASE_URL)")
dst = os.path.expanduser(f"~/newspaper-before-0.7.0-{time.strftime('%Y%m%d-%H%M%S')}.db")
s = sqlite3.connect(src); d = sqlite3.connect(dst)
with d: s.backup(d)
print("backup:", dst, "| articles:", d.execute("select count(*) from articles").fetchone()[0], "| integrity:", d.execute("pragma integrity_check").fetchone()[0])
PY
```

> **Replacing a database file?** Always delete its `-wal` and `-shm` files first (app stopped). A main `.db` paired with a `-wal` from a *different* copy makes SQLite report
> `database disk image is malformed`. (`deploy/restore.sh` does this for you.)

## 2. Apply the integration ZIP
```bash
cd ~/the-daily-archive
unzip -l ~/daily-archive-0.7.0-integration.zip | head -80          # optional: see exactly what will be written
unzip -o ~/daily-archive-0.7.0-integration.zip -d .                # -o overwrites ONLY the listed files
cat docs/MANIFEST_0.7.0.txt                                         # A = added, M = modified
```
Files you have edited yourself and that are in the manifest as **M** will be replaced. If you changed any of them, diff against your backup first
(`tar -xzf … ; diff -u old new`). Your `backend/.env` and database are not in the ZIP.

## 3. Install dependencies
```bash
cd backend
source .venv/bin/activate || { python3 -m venv .venv && source .venv/bin/activate; }
pip install -r requirements.txt            # unchanged: 0.7.0 adds NO new Python dependency
cd ../frontend
npm ci                                      # uses the package-lock.json you already have; no new npm dependency
```

## 4. Configure keys (optional)
Everything works with no keys (GDELT, Google News RSS and publisher RSS are keyless).
```bash
cd backend
[ -f .env ] || cp .env.example .env
nano .env        # your existing .env was NOT touched; add only what you want, see .env.example:
#   NEWSDATA_API_KEY=...      optional provider; leave empty to keep it off
#   ADMIN_TOKEN=...           optional; protects POST /api/sync etc. (send header X-Admin-Token)
#   LOG_DIR=./logs            optional rotating log files
```

## 5. Migrate the database
Automatic and additive at startup. To run it explicitly (and see that it is a no-op the second time):
```bash
cd backend && source .venv/bin/activate
python -c "from app.migrations import run_migrations; run_migrations(); run_migrations(); print('migrations ok')"
sqlite3 newspaper.db 'pragma integrity_check;' 2>/dev/null || python3 -c "import sqlite3;print(sqlite3.connect('newspaper.db').execute('pragma integrity_check').fetchone())"
```
Nothing is deleted or rewritten. The `maintenance` job (first scheduler tick) then fills the new columns for old articles (canonical URL, publisher domain, country/language *with provenance*) and groups them into developing stories.

## 6. Start
```bash
# backend  (terminal 1)
cd ~/the-daily-archive/backend && source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
# frontend (terminal 2) - dev server, /api is proxied to the backend automatically (no localhost in the bundle)
cd ~/the-daily-archive/frontend && npm run dev            # http://localhost:5173
# production build instead:   npm run build   (serve dist/ with nginx - see docs/DEPLOYMENT.md)
```

## 7. Test it
```bash
cd ~/the-daily-archive/backend && source .venv/bin/activate && pytest -q          # expect 187 passed, 4 skipped (Redis not installed)
cd ../frontend && npm test && npm run build                                        # expect 46 passed, build ok

# LIVE source check (needs internet, read-only, does not touch your database):
cd ../backend && python -m app.tools.verify_feeds                                  # every RSS feed + 1 Google News feed + 1 GDELT query
python -m app.tools.verify_feeds --only gdelt --gdelt-queries 3

# With the backend running:
curl -s localhost:8000/api/health/deep | python3 -m json.tool
curl -s -X POST 'localhost:8000/api/sync?provider=rss,gdelt'                       # returns immediately
sleep 60; curl -s localhost:8000/api/sync/status | python3 -m json.tool
curl -s localhost:8000/api/providers | python3 -m json.tool                        # per-provider health
curl -s 'localhost:8000/api/sources/status' | python3 -c "import sys,json; [print(f['status'],f['http_status'],f['label']) for f in json.load(sys.stdin)['feeds'] if f['status']!='ok']"
curl -s 'localhost:8000/api/global/news?region=Africa&limit=5' | python3 -m json.tool | head -40
curl -s 'localhost:8000/api/global/news?language=es&limit=5' | python3 -m json.tool | head -40
curl -s 'localhost:8000/api/events?limit=5' | python3 -m json.tool

# Recommendations: follow anything (aliases optional), then look at the feed and the reasons
curl -s -X POST localhost:8000/api/topics -H 'Content-Type: application/json' -d '{"name":"OpenAI","type":"Company"}'
curl -s 'localhost:8000/api/recommendations/feed?limit=5' | python3 -m json.tool | head -60
curl -s localhost:8000/api/recommendations/diagnostics | python3 -m json.tool | head -60
```

## 8. Deploy
See `docs/DEPLOYMENT.md` (Docker Compose and bare-metal systemd/nginx, backups, restore, security checklist).

## Roll back
```bash
cd ~ && rm -rf the-daily-archive && tar -xzf daily-archive-project-<STAMP>.tar.gz          # restores code + the DB file inside it
# or only the database (app stopped):  rm -f backend/newspaper.db-wal backend/newspaper.db-shm && cp ~/newspaper-before-0.7.0-<stamp>.db backend/newspaper.db
```
The upgraded database is a superset of the old one (extra columns/tables); the old 0.5/0.6 code ignores them, so a code-only rollback also works.

## What changed and why (important files)
| File(s) | Change |
|---|---|
| `backend/app/http_client.py` | **new** – polite HTTP: per-key spacing, exponential backoff + jitter, `Retry-After`, size caps, redirect/timeouts handling |
| `backend/app/providers/{rss,gdelt,google_news,newsdata}.py` | **new** – hardened RSS/Atom parser; GDELT with rate-limit detection; Google News editions/search; NewsData (always sends a filter, quota aware) |
| `backend/app/news_sources.py` | **rewritten** – ~95 feeds with country/language/quality, **NHK 404 replaced**, GDELT query plan (24), Google News editions, publisher registry |
| `backend/app/ingestion.py` | **new** – the single pipeline: validation, URL identity, same-publisher duplicates, date integrity, metadata with provenance, legacy back-fill, exact counters |
| `backend/app/sync_manager.py` | **new** – scheduler (one asyncio task), DB lease, provider jobs, GDELT rotation/cache/backoff, persisted health, run history, graceful shutdown |
| `backend/app/events.py`, `routers/world.py` | **new** – developing stories, timelines, global desk, regions/languages/countries, provider and run endpoints |
| `backend/app/topic_matching.py`, `recommendation_service.py`, `topics.py` | **new/rewritten** – dynamic topic profiles, persisted matches, transparent scoring, honest reasons, diagnostics; registry extended (concepts, related terms, ambiguity rules) |
| `backend/app/models.py`, `migrations.py` | additive columns (articles, followed_topics) and new tables; indexes |
| `backend/app/routers/news.py`, `main.py`, `serializers.py`, `schemas.py`, `config.py`, `routers/system.py` | filters/pagination, persisted follow/unfollow, non-blocking sync, error shape, lifespan/logging, deep health, settings |
| `backend/app/feed_service.py`, `global_news_service.py` | now thin compatibility layers (old imports keep working) |
| `backend/app/tools/verify_feeds.py`, `backend/scripts/export_contract_fixtures.py` | live source verifier; contract-fixture exporter |
| `backend/tests/*` | 8 new test modules + updated `conftest.py` |
| `frontend/src/{types.ts,api.ts,App.tsx,style.css}` | relative `/api`, new types, non-blocking sync with polling, For You feed + reasons, aliases |
| `frontend/src/components/{WorldDesk,DevelopingStories,SourcesPanel,ErrorBoundary}.tsx`, `StoryCards.tsx`, `ArticlePage.tsx` | global desk, timelines, source health, provenance, reasons, error boundaries |
| `frontend/src/test/contract/*.json`, `*.test.ts(x)` | real-API contract fixtures and 31 new tests |
| `frontend/vite.config.ts`, `frontend/.env.example` | dev proxy for `/api`; no hard-coded localhost |
| `docker-compose.yml`, `.env.example`, `backend/Dockerfile`, `frontend/Dockerfile`, `.dockerignore`, `deploy/*` | deployment: compose, nginx, systemd, backup/restore |
| `docs/*`, `README.md` | documentation |

# Deploying The Daily Archive

Two supported ways to run it on an Ubuntu server, a VPS or any Linux host:

* **A. Docker Compose** – one command, nginx + backend, data in named volumes.
* **B. Bare-metal with systemd + nginx** – no Docker.

Both run **one backend worker** (the news scheduler lives in the process and SQLite is a single-writer database).

```
browser ──► nginx :80/:443 ──┬─► /           static React build
                             └─► /api/*  ──► uvicorn (127.0.0.1:8000 / backend:8000) ──► SQLite (persistent volume/dir)
                                                         └─► background scheduler ──► RSS · Google News · GDELT · NewsData (optional)
```

The backend is never published to the internet directly, and the database lives **outside** the web root.

> **Honesty note.** The Docker files, nginx configs and systemd unit could not be built/executed in the environment where
> this release was prepared (no Docker/nginx there). Their syntax was checked and the *application commands* inside them
> (uvicorn start, migrations, backup/restore, graceful shutdown) were run for real. Treat the first deployment as a
> verification step and use the checks in §8.

---
## 1. Requirements
* Ubuntu 22.04/24.04 (any systemd Linux works), 1 vCPU, 1 GB RAM minimum (more if you run Ollama on the same box).
* Outbound HTTPS to the news hosts: `api.gdeltproject.org`, `news.google.com`, publisher domains, `newsdata.io` (optional).
* Optional: [Ollama](https://ollama.com) on the host for the AI explanation/chat features. Everything else works without it.

## 2. Option A — Docker Compose
```bash
# 1) install Docker (Ubuntu)
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2
sudo usermod -aG docker "$USER"          # log out/in once

# 2) get the project onto the server (git clone, rsync or unzip), then:
cd the-daily-archive
cp .env.example .env
nano .env                                  # CORS_ORIGINS = the URL people will open; optional ADMIN_TOKEN / NEWSDATA_API_KEY

# 3) build and start
docker compose up -d --build
docker compose ps                          # backend should become "healthy"
curl -s http://localhost:${WEB_PORT:-8080}/api/health
```
Open `http://<server>:8080`. For HTTPS put Caddy/nginx/Traefik or a Cloudflare tunnel in front of port 8080, or use Option B's TLS section.

**Update to a new version**
```bash
docker compose build && docker compose up -d      # migrations run automatically at startup; data volume is untouched
```
**Logs:** `docker compose logs -f backend` (also persisted in the `archive_logs` volume as `daily-archive.log`, rotated 10 MB × 5).

**Using an existing SQLite file** (e.g. your current `newspaper.db`):
```bash
docker compose up -d --no-deps backend && docker compose stop backend
docker run --rm -v "$(docker volume ls -q | grep archive_data)":/data -v "$PWD":/src alpine \
  sh -c 'cp /src/backend/newspaper.db /data/newspaper.db && chown 10001:10001 /data/newspaper.db*'
docker compose up -d
```
(Copy the `-wal`/`-shm` files only if the app was killed uncleanly; otherwise copy a `deploy/backup.sh` snapshot.)

## 3. Option B — Bare-metal Ubuntu with systemd + nginx
```bash
sudo apt-get update && sudo apt-get install -y python3-venv nginx nodejs npm rsync   # Node 20+ recommended (nodesource) for the build
sudo useradd --system --home /opt/daily-archive --shell /usr/sbin/nologin dailyarchive
sudo mkdir -p /opt/daily-archive /var/lib/daily-archive /var/log/daily-archive /etc/daily-archive /var/www/daily-archive
sudo rsync -a --exclude node_modules --exclude .venv --exclude '*.db*' --exclude .env ./ /opt/daily-archive/
sudo chown -R dailyarchive: /var/lib/daily-archive /var/log/daily-archive
```
**Backend**
```bash
cd /opt/daily-archive/backend
sudo -u dailyarchive python3 -m venv .venv
sudo -u dailyarchive .venv/bin/pip install -r requirements.txt
sudo install -m 640 -o root -g dailyarchive /dev/null /etc/daily-archive/backend.env
sudo tee /etc/daily-archive/backend.env >/dev/null <<'ENV'
DATABASE_URL=sqlite:////var/lib/daily-archive/newspaper.db
LOG_DIR=/var/log/daily-archive
CORS_ORIGINS=https://news.example.com
REDIS_URL=
# ADMIN_TOKEN=...      NEWSDATA_API_KEY=...      (see backend/.env.example for every option)
ENV
sudo cp /opt/daily-archive/deploy/daily-archive.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now daily-archive
systemctl status daily-archive --no-pager
```
**Frontend + nginx**
```bash
cd /opt/daily-archive/frontend && npm ci && npm run build
sudo rsync -a --delete dist/ /var/www/daily-archive/
sudo cp /opt/daily-archive/deploy/nginx-host.conf.example /etc/nginx/sites-available/daily-archive
sudo sed -i 's/news.example.com/YOUR.DOMAIN/' /etc/nginx/sites-available/daily-archive
sudo ln -sf /etc/nginx/sites-available/daily-archive /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx
sudo apt-get install -y certbot python3-certbot-nginx && sudo certbot --nginx -d YOUR.DOMAIN      # HTTPS
```
**Homelab without a domain:** use `server_name _;` and browse to `http://<server-ip>/`.

## 4. Configuration reference
`backend/.env.example` lists every variable with its default. The ones that matter in production:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `sqlite:////var/lib/daily-archive/newspaper.db` (absolute path on a persistent disk/volume) |
| `CORS_ORIGINS` | exact URL(s) users open; only needed if the browser calls the API from a different origin than the page |
| `ADMIN_TOKEN` | if set, `POST /api/sync`, `/api/recommendations/reindex`, `/api/events/rebuild` need header `X-Admin-Token` |
| `NEWSDATA_API_KEY` | optional provider; **empty = provider fully off** |
| `GDELT_*`, `RSS_*`, `GOOGLE_NEWS_*` | pacing and intervals (defaults are conservative) |
| `DISABLE_SCHEDULER=1` | no background sync (manual `POST /api/sync` still works) |
| `LOG_DIR`, `LOG_LEVEL` | rotating file logs (10 MB × 5) in addition to the console |

**Secrets:** keep `.env` / `backend.env` out of git (`.gitignore` already excludes them), `chmod 640`, readable only by the service user.
No API key is ever returned by any endpoint (this is covered by an automated test). Rotate any key that has ever been in a ZIP or chat.

The frontend needs **no** build-time configuration: it calls the relative path `/api`. Do not set `VITE_API_URL` unless the API is on another origin.

## 5. Database migrations
Migrations are **additive and automatic**: on startup the app creates missing tables, adds missing columns (with safe defaults) and indexes.
It never drops or rewrites existing data. Run them by hand (e.g. before a maintenance window) with:
```bash
cd backend && .venv/bin/python -c "from app.migrations import run_migrations; run_migrations()"
```
Legacy articles are enriched in the background by the `maintenance` job (canonical URL, publisher domain, country/language **with provenance**,
developing-story grouping). Nothing is invented: unknown stays unknown.
**Take a backup before upgrading** (§6).

## 6. Backup & restore
`deploy/backup.sh` makes a consistent, integrity-checked snapshot using SQLite's online backup (safe while the app runs) and keeps the newest N.
```bash
sudo DB_PATH=/var/lib/daily-archive/newspaper.db BACKUP_DIR=/var/backups/daily-archive /opt/daily-archive/deploy/backup.sh
# nightly at 03:15:
echo '15 3 * * * root DB_PATH=/var/lib/daily-archive/newspaper.db BACKUP_DIR=/var/backups/daily-archive /opt/daily-archive/deploy/backup.sh' | sudo tee /etc/cron.d/daily-archive-backup
```
Docker volume: `sudo DB_PATH="$(docker volume inspect -f '{{.Mountpoint}}' $(docker volume ls -q | grep archive_data))/newspaper.db" BACKUP_DIR=/var/backups/daily-archive deploy/backup.sh`

**Restore** (stop the app first):
```bash
sudo systemctl stop daily-archive          # or: docker compose stop backend
sudo DB_PATH=/var/lib/daily-archive/newspaper.db deploy/restore.sh /var/backups/daily-archive/newspaper-<stamp>.db.gz
sudo systemctl start daily-archive
```
The restore script verifies the backup, keeps the current file as `*.before-restore.*`, and removes stale `-wal/-shm` files.
Copy backups off the machine too (rsync/rclone). A backup on the same disk is not a disaster-recovery plan.

## 7. Operations
* **Health:** `GET /api/health` (liveness), `GET /api/health/deep` (database, providers, scheduler; `status: degraded` if the DB is unreachable or *every* provider is failing).
* **News status:** `GET /api/providers`, `/api/sources/status` (per-feed HTTP status, failures, next retry), `/api/sync/runs` (history with exact counters). The UI's **Sources** page shows the same.
* **Manual sync:** UI button, or `curl -X POST 'http://localhost:8000/api/sync?provider=rss,gdelt'` (add `-H "X-Admin-Token: …"` if configured). It returns immediately; poll `/api/sync/status`.
* **Shutdown:** `SIGTERM` stops the scheduler, lets the in-flight job record its run, releases the lease; a crash is repaired at next start.

## 8. Verify a fresh deployment (do this once)
```bash
curl -s localhost:8000/api/health/deep | python3 -m json.tool
# Probe every configured source live (read-only, does not touch your database):
cd /opt/daily-archive/backend && sudo -u dailyarchive .venv/bin/python -m app.tools.verify_feeds
.venv/bin/python -m app.tools.verify_feeds --only gdelt --gdelt-queries 2     # GDELT: expect OK, or FAIL 429 with a clear message
.venv/bin/python -m app.tools.verify_feeds --only google --google-feeds 3
NEWSDATA_API_KEY=… .venv/bin/python -m app.tools.verify_feeds --only newsdata
```
Feeds that fail (`FAIL … http=404`) should be removed or replaced in `backend/app/news_sources.py`; the app already isolates them, backs them off and disables a feed after 5 consecutive 404/410 (re-probing daily).

## 9. SQLite: limits and the upgrade path
SQLite in WAL mode comfortably serves a personal/household/small-team deployment: many concurrent readers, one writer, ~hundreds of articles per sync.
Limits to know: single host (no horizontal scaling), one writer at a time (the app uses a 15 s busy timeout and short transactions; read paths degrade gracefully when busy), keep the file on local disk (not NFS).
**If you outgrow it** (many simultaneous users, multiple app servers): the code uses SQLAlchemy, so move to PostgreSQL by pointing `DATABASE_URL` at it
(`postgresql+psycopg://…`, add `psycopg[binary]` to requirements), copy data with `pgloader` or a SQLAlchemy script, run multiple workers (the DB lease already prevents duplicate sync jobs), and replace `migrations.py` with Alembic.
Nothing in 0.7.0 requires this move.

## 10. Security checklist
- [ ] `.env`/`backend.env` not in git, mode 640. [ ] HTTPS in front (certbot). [ ] Port 8000 not exposed (compose: not published; systemd: 127.0.0.1).
- [ ] `ADMIN_TOKEN` set if the site is reachable beyond your LAN. [ ] Firewall: allow 80/443 (and 22), deny the rest (`sudo ufw allow OpenSSH && sudo ufw allow 'Nginx Full' && sudo ufw enable`).
- [ ] Backups copied off-box. [ ] Database file is outside the web root (nginx also 404s `*.db`, `*.env`, `*.log`).
- Reading endpoints are open by design (personal edition). Bookmarks/topics/preferences are **shared by everyone who can reach the site** – this is a single-user app; put it behind your VPN/SSO/basic-auth if exposed.

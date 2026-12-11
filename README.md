# The Daily Archive — v0.7.0 (global personal newspaper)

> **0.7.0** adds a reliable multi-provider global news engine, developing stories with timelines, a dynamic explainable recommendation engine, a background sync system with persisted provider health, and production deployment files. Start with [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and [docs/NEWS_PIPELINE.md](docs/NEWS_PIPELINE.md). Upgrading from 0.5/0.6: [docs/INTEGRATION_0.7.0.md](docs/INTEGRATION_0.7.0.md).

React + TypeScript + Vite frontend, FastAPI + SQLAlchemy + SQLite backend, local Ollama, optional Redis.
No cloud AI, no Firebase, no API keys required.

## What changed in 0.5.0

* **AI News Companion** (one per article page): section-first, whole-paper retrieval, follow-ups, comparisons,
  history; every answer lists the stories it retrieved and which it cited; unsupported numbers, quotes and names
  are removed; with no evidence it says so instead of guessing.
* **Layered retrieval** (`retrieval.py`): (1) open article / section / conversation, (2) whole archive with
  view-count, bookmark and earlier-citation signals, (3) Google News RSS and Wikipedia only when local evidence is thin.
  Entities in the question (Manchester United, OpenAI, Women's World Cup…) are hard anchors, so unrelated football,
  politics or local sport can no longer leak in.
* **Source-grounded explanations** (`explanation_service.py`): What happened / Why it matters / Background / What next,
  built only from publisher material; unsupported details are stripped (with one guided retry); the Sources list is
  built by the server; Regenerate button; Redis + SQLite caching.
* **Image pipeline** (`image_service.py`): per-article, validated images; generic/default images and images shared by
  unrelated stories are never served; unreachable or tiny images are rejected; typographic placeholders otherwise.
* **Memory**: conversations, summaries and retrieved-article links in SQLite; Redis is only a cache and the app runs
  without it (auto-reconnects).
* **Editorial UI**: front page with lead / second tier / desk briefs, article page with related stories, one
  collapsible chatbot, mobile layouts.
* **Backend split** into routers and services instead of one large `main.py`.

## Environment

Copy `backend/.env.example` to `backend/.env` (an existing `.env` keeps working unchanged; the new settings are optional).

## Ubuntu install

```bash
sudo apt update && sudo apt install -y python3-venv redis-server nodejs npm
# Ollama: https://ollama.com/download   then:  ollama pull gemma3:1b
cd the-daily-archive/backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt            # add requirements-dev.txt to run tests
cd ../frontend && npm install
```

## Run

```bash
# backend (from the-daily-archive/backend, venv active)
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
# frontend (from the-daily-archive/frontend)
npm run dev          # http://127.0.0.1:5173
```

Redis is optional (`docker compose -f compose.redis.yml up -d` or `sudo systemctl start redis-server`).

## Database upgrade

Automatic and additive on startup (`app/migrations.py`): adds columns/tables/indexes; never drops or rewrites articles,
bookmarks, preferences, topics or chats. Back up `newspaper.db` first anyway.

New columns — `articles`: `updated_at, image_source, image_status, image_checked_at, image_attempts,
detailed_summary_sources, explanation_version, explanation_at`; `chat_conversations`: `summary, client_id, message_count`;
`chat_messages`: `meta_json`; `article_views`: `section, topics_json`.
New tables — `conversation_articles`, `image_blocklist`. New indexes on `articles(published_at, source_url, image_status)`.
Explanations written by older versions are kept in the database but regenerated on demand (their text had no source list).

## API additions

`POST /api/chat` · `GET /api/chat/article/{id}/latest` · `GET/DELETE /api/chat/conversations/{id}` ·
`GET /api/news/{id}/related` · `POST /api/news/{id}/detail {"regenerate":true}` · `POST /api/images/enrich` ·
`GET /api/images/audit` · `GET /api/health/deep` · `GET /api/ai/status`. All previous routes still work.

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && python -m pytest tests -q   # Redis tests start their own redis-server if installed
cd frontend && npm test && npm run build
```

## Notes & limits

* A 1B model follows instructions loosely. The grounding guard removes unsupported numbers, quotes and names, but it
  cannot prove every sentence true — use the cited links for anything important.
* RSS feeds usually give only an excerpt; explanations say when they are based on an excerpt only.
* Privacy: conversations are tied to an anonymous per-browser id; bind the API to 127.0.0.1 (the default).

## Personalized recommendations (0.6.0)

The **For You** page ranks stories using followed topics and reading history.
The implementation is intentionally lightweight: it does not call Ollama for
headline classification. It uses the canonical multi-word entity registry in
`backend/app/topics.py`, extracts useful headline keywords after stopword
filtering, and stores article-to-entity and article-to-topic links in SQLite.

New additive tables:
- `article_entities`: canonical entity key, display name, entity type and desk.
- `article_topics`: extracted headline keywords and broad section labels.

API endpoints:
- `GET /api/recommendations?limit=40` — ranked stories with score, reasons and matched entities.
- `POST /api/recommendations/reindex` — index articles that do not yet have topic/entity links.
- `GET /api/news/{article_id}/signals` — inspect the entities and topics detected for an article.

Scoring favors explicit follows, then followed keyword/section matches, with a
small reading-history signal. Already-read stories are slightly down-ranked,
and a section diversity cap prevents the feed being dominated by one desk.
When there are no follows or reading history yet, the endpoint falls back to
recent stories rather than inventing a personalized profile.

To use it after installing the update, start the backend and frontend as usual,
then open **For You** in the left navigation. Existing SQLite data is preserved;
new tables are created automatically by the additive migration.


## Global news ingestion (free-first)

The backend combines three source layers into the same SQLite archive:

- **GDELT DOC API**: keyless global discovery across international reporting. The sync uses six broad desks (world affairs, business, technology, science, sports and entertainment) and queries a rolling 24-hour window. GDELT requests are spaced to avoid hammering the service.
- **Publisher RSS**: ~95 feeds from international, regional and non-English publishers (BBC incl. its regional and language services, Al Jazeera, The Guardian, DW, France 24, NPR, CBC, ABC Australia, NHK (Japanese), Le Monde, El País, The Hindu, …). The old NHK World feed returned HTTP 404 and was replaced. See `backend/app/news_sources.py`.
- **NewsData.io (optional)**: set `NEWSDATA_API_KEY` in `backend/.env` to activate its free tier. No key is required for GDELT or RSS.

Copy `backend/.env.example` to `backend/.env` if you want to configure the optional provider. Never commit API keys. A background scheduler (one controlled asyncio task) runs each provider on its own interval (RSS 20 min, Google News 30 min, GDELT 15 min with 2 rotated queries per cycle, NewsData 60 min if keyed) and records every run. `POST /api/sync` starts a sync in the background and returns immediately; poll `GET /api/sync/status`.

Monitoring endpoints:

- `GET /api/sources` — configured publisher feeds and provider status.
- `GET /api/sources/status` — latest provider health and sync status.
- `GET /api/sync/status` — last sync totals and live archive count.

GDELT articles retain source country and language metadata when supplied by the provider. The local archive stores discovered stories over time; GDELT itself is a rolling discovery window, not a complete historical database. Free provider quotas, publisher coverage, language indexing and feed reliability mean no free service can guarantee every story from every country. Forecasts or likely next developments should be labelled analysis, not reported as fact.

## What's new in 0.7.0

* **Providers & throttling** – GDELT queries are rotated, strictly sequential, cached, retried with exponential backoff / `Retry-After`, and failures are persisted and recovered later. Google News RSS editions, publisher RSS and optional NewsData.io all share one ingestion pipeline; a failing source never affects the others.
* **Archive integrity** – URL normalisation, same-publisher duplicate detection, original publication dates never overwritten, `date_basis` provenance, country/language **with the source of each value** (never guessed), exact sync counters reconciled against `COUNT(*)`.
* **Global desk** – region (Asia, Europe, North America, South America, Africa, Middle East, Oceania, India), language and desk filters, pagination, provenance panel on every article.
* **Developing stories** – reports of the same event from different publishers grouped with a chronological, attributed timeline (`/api/events`).
* **Recommendations** – follow *any* topic (optional aliases); matches are persisted and back-filled immediately; ranking is a transparent score; every reason shown is derived from a component that actually applied (`/api/recommendations/feed`, `/diagnostics`).
* **Operations** – `/api/providers`, `/api/sources/status`, `/api/sync/runs`, deep health, optional `ADMIN_TOKEN`, rotating logs, Dockerfiles + compose, nginx and systemd configs, backup/restore scripts, `python -m app.tools.verify_feeds` for live source checks.

### New / changed endpoints (all old routes are unchanged)
`GET /api/global/news` · `GET /api/regions|languages|countries` · `GET /api/events` · `GET /api/events/{id}` · `POST /api/events/rebuild` · `GET /api/providers` · `GET /api/sync/runs` · `GET /api/recommendations/feed` · `GET /api/recommendations/diagnostics`.
Extended: `/api/news` and `/api/search` gain `region, country, language, provider, since, until, sort, offset` (array response preserved; totals in `X-Total-Count`); `POST /api/topics` accepts `aliases` and returns `matching_articles`; `POST /api/sync` is non-blocking (`?wait=true` to wait, `?provider=rss,gdelt`); every article carries provenance fields.

### Tests
```bash
cd backend && pytest                      # 187 tests (4 Redis tests skip unless redis-server is installed)
cd frontend && npm test && npm run build  # 46 tests + production build
python -m app.tools.verify_feeds          # LIVE probe of every configured source (needs internet; read-only)
```

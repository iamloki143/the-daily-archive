# The Daily Archive — v0.5.0 (intelligent personal newspaper)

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

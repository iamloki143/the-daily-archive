# 0.7.1 — relevance-ranked search + recommendation scenario test

## What changed
**New:** `backend/app/search_service.py`, `backend/tests/test_search.py`, `backend/tests/test_recommendation_scenario.py`
**Modified:** `backend/app/migrations.py` (creates the FTS5 index + triggers, additive), `backend/app/routers/news.py` (`/api/search` rewritten, 2 new routes)

## Search
`GET /api/search` still returns a JSON array (existing frontend works unchanged). New optional params:
`source`, `since`, `until`, `sort=relevance|date`. New response headers: `X-Search-Mode` (`all_terms`, `all_terms+any_term`, `any_term`, `substring`),
`X-Search-Engine`, `X-Search-Expanded` (alias phrases that were added). Items carry `search_score`.
`GET /api/search/diagnostics?q=...` -> `verdict` = `ok | filtered_out | not_indexed | not_collected`.
`POST /api/search/reindex` (admin token if `ADMIN_TOKEN` set) rebuilds the index.

Migration: runs automatically at startup, never modifies `articles`. Verified on a copy of your `newspaper.db.backup`
(369 articles, 369 indexed, integrity ok, safe to run twice). To roll back: `DROP TABLE article_fts;` plus the three `articles_fts_*` triggers.

## Tested
Backend 200 passed / 4 skipped (was 187 / 4). Frontend 46 passed, build OK.

## Limits
Lexical search + curated aliases (`SEARCH_SYNONYMS`, entity registry), not embeddings. Stories sharing no words and no known alias are not linked.

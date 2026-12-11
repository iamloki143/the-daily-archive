# News pipeline, recommendations and data quality (0.7.0)

## 1. Providers

Every provider returns plain entries; **all of them go through one pipeline** (`app/ingestion.py`). A provider that is down only affects itself.

| Provider | Key | What it gives | How it is used | Verified facts (docs checked while building) |
|---|---|---|---|---|
| **Publisher RSS/Atom** | no | ~95 feeds: world + regional (Asia, Europe, Africa, Latin America, Middle East, North America, Oceania), India, business, technology, science, sport, entertainment, **and non-English** (es, pt, fr, de, it, ar, hi, ta, tr, ru, uk, ja) | every `RSS_INTERVAL_MINUTES` (20), each host ≥1 s apart | URLs are publisher-documented/widely published but **not live-probed at build time** – see §6 |
| **Google News RSS** | no | 16 country/language editions × 7 topics, plus a keyword search per followed topic | `GOOGLE_NEWS_INTERVAL_MINUTES` (30), 6 feeds/cycle, ≥3 s apart | Public RSS endpoints (`/rss`, `/rss/headlines/section/topic/<TOPIC>`, `/rss/search?q=`, params `hl gl ceid`). **No official API or published terms** – best-effort. Item links are `news.google.com` redirects; the real publisher comes from `<source url>` |
| **GDELT DOC 2.0** | no | global index, `sourcecountry:`/`sourcelang:` filters, `maxrecords ≤ 250`, rolling ~3 months window | 24 rotated queries (6 topics, India, 9 languages, 8 countries), **2 per 15 min**, one at a time, ≥10 s apart | GDELT publishes **no numeric rate limit**; its guidance is roughly one query per several seconds. `seendate` is when GDELT *first saw* the article, not publication time |
| **NewsData.io** | optional | latest news with `country`/`language`/`category` filters | only if `NEWSDATA_API_KEY` is set; ≤3 requests/cycle, daily budget `NEWSDATA_DAILY_REQUEST_LIMIT` (150) | Free plan: 200 credits/day, 30 per 15 min, ≤10 results/request, ~12 h delay, last 48 h. A request **must** include a filter parameter (the old code sent none and would have been rejected). v2 of the API exists; v1 `/api/1/latest` is documented as still working – the base URL is configurable (`NEWSDATA_BASE_URL`) |

Not added: Reuters/AP (no public RSS), Common Crawl/CC-News (a bulk dataset, not a live news API), paid APIs. Add publishers by editing `app/news_sources.py`.

### GDELT 429 handling (the problem from your tests)
Old behaviour: six queries back-to-back at a fixed 5.2 s gap, one attempt each → 4 × HTTP 429.
Now (`http_client.py`, `sync_manager.run_gdelt`):
* strictly sequential, `GDELT_MIN_INTERVAL_SECONDS` = 10 between requests; 2 queries per cycle (rotation, least-recently-successful first → all 24 are covered in ~3 h);
* HTTP 429/5xx and timeouts: exponential backoff + jitter, `Retry-After` honoured; a wait longer than `HTTP_MAX_RETRY_AFTER_SECONDS` (90 s) is **deferred** (the query's retry time is persisted) instead of blocking a worker;
* a plain-text "limit requests" body returned with HTTP 200 is also recognised as rate limiting;
* after a 429 the cycle **stops** (no hammering) and the provider's next run is pushed out;
* identical queries are cached for `GDELT_CACHE_MINUTES`; failed queries keep `next_retry_at` in `source_state` (5 → 15 → 45 → 135 → 360 min, cap 12 h) and are retried by later cycles, also after a restart;
* RSS, Google News and NewsData are unaffected by any GDELT failure (tested).

## 2. Feeds: errors, NHK
Every feed has persisted health (`source_state`): HTTP status, last success, consecutive failures, next retry. Redirects (≤5), timeouts (18 s), malformed XML (bare `&`, control characters repaired), HTML-instead-of-feed pages and XML entity bombs (rejected) are handled; 403 backs off ≥6 h, 404/410 ≥2 h, and **5 consecutive 404/410 disable the feed** (re-probed every 24 h). A failing source is counted as failed – never as successful.
**NHK World** (`…/nhkworld/en/news/feeds/`, HTTP 404 in your test) was removed. NHK publishes no English-text feed at a stable address that I could confirm; it is replaced by NHK's Japanese-language *International* and *Business* feeds (`nhk.or.jp/rss/news/cat6.xml`, `cat5.xml`, listed as working by a third-party feed monitor, **not probed by me**). If they 404 on your server the app will disable them by itself.

## 3. Ingestion rules
1. **Validate:** needs a title (≥8 chars) and an http(s) link.
2. **URL identity:** scheme, `www.`/`m.`, fragments, tracking parameters (`utm_*`, `fbclid`, `ocid`, …), trailing slashes, parameter order are ignored.
3. **Duplicates:** same URL → duplicate. Same **publisher** + same/near-identical headline (≥0.92 similarity, 14 days) → duplicate (so BBC via RSS, Google News and GDELT collapse to one row; `bbc.com` ≡ `bbc.co.uk`).
   **Different publishers** reporting the same story are *kept* as separate reports and grouped into a developing story.
4. **Dates:** `published_at` is the *original* publication time and is never overwritten by later observations. `date_basis` says where it came from: `published`, `updated` (feed gave only a last-updated time), `provider_seen` (GDELT), or `ingested` (the source gave no usable date → the row stores collection time and says so; the old code silently used "now"). Dates in the future are not trusted. Zone-less dates are read as UTC.
   Also stored: `first_ingested_at`, `last_ingested_at`, `latest_update_at` (the publisher's newer update time, if any).
5. **Metadata with provenance** – a value is only stored if one of these supplied it, and the source is recorded:
   * country (of the *publisher*): `provider` (GDELT `sourcecountry`, NewsData; a list with several countries is discarded) → `feed` (feed configuration) → `publisher` (registry of ~160 outlets) → `domain` (unambiguous country-code TLD, e.g. `.de`; `.io/.tv/.co/.ai…` excluded). The Google News *edition* country is never used. Nothing is inferred from what an article is about.
   * language: `provider` → `feed` (configured or channel-declared) → `publisher` → `detected` – a dependency-free stop-word/script detector that returns *nothing* for short or ambiguous text (≥40 letters and ≥7 words for Latin script, ≥3 stop-word hits).
   * region: derived from the country (one region per country, Egypt→Africa, Türkiye→Middle East; "India" is a country filter).
   Articles without these remain **unlabelled**; `/api/regions|languages|countries` report how many.
6. **Category:** existing classifier; **article type** (`report|analysis|opinion|speculative`) from headline/URL cues only – a heuristic, *not* fact-checking, and labelled that way in the API and UI.
7. Original titles and links are preserved; nothing is translated or rewritten. RSS excerpts are stored; article bodies are not scraped.

### Counters (exact definitions; recorded per run in `sync_runs`)
`received` = entries offered · `invalid` · `duplicate_url` · `duplicate_headline` · `refreshed` (subset of duplicate_url that gained information) · `inserted` = new rows.
Invariant (tested): `received = invalid + duplicate_url + duplicate_headline + inserted`. Each run also stores `articles_before/after` (COUNT) and flags if `after − before ≠ inserted` (a second writer touched the archive).
**The "697 added vs +75 live" discrepancy.** In the original code `POST /api/sync` returned `status: already_running` *together with the previous run's totals* (`added: 697`) and `running: False` while another sync was in progress; the app also starts a sync at boot, so a manual click often hit that path. I reproduced this against your original `feed_service.py`. I cannot prove it explains your exact numbers without your logs, but it is a confirmed way to get them. Now: `added/checked` always describe the **last finished run**, an in-flight run is reported separately as `current_run`, and the exact per-run numbers are in `/api/sync/runs`.

## 4. Developing stories (`app/events.py`)
Headline tokens (stop-words dropped, light stemming) + canonical entity tokens (so *Man Utd* = *Manchester United*), IDF-weighted cosine similarity ≥ `EVENT_SIMILARITY_THRESHOLD` (0.33), ≥3 shared tokens of which ≥2 ordinary words, within `EVENT_WINDOW_HOURS` (96).
A story needs **≥2 reports from ≥2 publishers**; a new report joins the matching story (and two stories that both match are merged). The title is one member's own headline; the timeline is the member reports in publication order with publisher, country, language, time basis and type label. Reporting countries (from publisher metadata) and countries *named in headlines* are stored separately. No summary text is generated.
On your Dec 5 backup (369 articles) it found 14 stories. I read all 14: 13 were clearly the same event reported by different outlets (e.g. the Pakistan mine attack, the Fort Hood execution, the Cuba leaflet incident), one pairing (#1: Anthropic's security statement + a BBC explainer on online security) is plausible but not certain, and one Senate hearing was split into two stories. It is conservative by design: it prefers to leave related threads separate over merging different events.

## 5. Recommendations (`recommendation_service.py`, `topic_matching.py`)
Following **any** string works: a `TopicProfile` is built at run time from the registry (aliases, related products/parents/competitions, ambiguity rules) or, for unknown names, from the name plus optional user aliases (`POST /api/topics {"aliases": [...]}`). Typing an alias ("Man Utd") resolves to its entity.
Evidence tiers: **exact** (headline 1.0 · opening text 0.7 · body 0.4 + 0.05/extra mention, max 0.55) · **related** (0.5 / 0.35 / 0.2) · **keyword** for unknown multi-word topics (all significant words in the headline 0.55 / opening text 0.35; "Indian Economy" also matches "India's economy").
Guards: ambiguous aliases (`claude`, `apple`, `spurs`, `world cup`, `old trafford`…) count only with a context word in the same article; short all-caps names (`AI`, `UN`) are case-sensitive.
Matches are **persisted** (`topic_matches`): following back-fills *every* archived article immediately, new articles are matched on ingestion, unfollowing deletes the topic's matches; a per-topic cursor + profile hash heal the index after restarts or registry changes.

`score = relevance + category + history + freshness + quality − read − duplicate`
(relevance = best match + 0.3×other topics, cap 1.6 · category +0.12 only when you follow a *strict subset* of sections · history +0.05 per shared entity, max 0.10 · freshness 0.15·0.5^(age/48 h) · quality ±0.05 · read −0.15 · duplicate: 0.3×relevance same developing story, 0.5× near-identical headline.)
A category match plus freshness (≤0.27) can never outrank even a body-only topic match (0.4). With no follows and no reading history the feed is a plain "Recent story" list; with follows but no matches it is **empty with an explanation**, never filler.
**Reasons are generated from the components that contributed** (e.g. "Because you follow Manchester United — the headline mentions it (as “Man Utd”).", "Related to Rockstar Games — the opening text mentions “gta vi”.", "New development in a topic you follow." only when the story belongs to a developing story and is a later report). `GET /api/recommendations/diagnostics` shows the resolved profile, match counts and score breakdown.

## 6. Known limitations (read these)
* **Live providers were not reachable from the build environment.** No live HTTP success is claimed anywhere. Run `python -m app.tools.verify_feeds` on your server (§8 of DEPLOYMENT.md).
* Many feed URLs are unverified; some will 404 – the system handles that, but you should prune the list after the first run.
* GDELT/Google News are discovery sources with no SLA; Google News has no published terms. NewsData's free tier is delayed ~12 h and limited.
* "Complete history" is not claimed: GDELT exposes ~3 months, NewsData free 48 h, RSS only the latest items. History starts when *this* archive first collected a story and is kept forever.
* Country = the **publisher's** country, not where the event happened; unlabelled articles are excluded from region/language filters. Language detection is conservative and covers ~40 languages by script/stop-words.
* Event grouping and article-type labels are heuristics; they are labelled as such and can be wrong. Entity/alias coverage beyond the built-in registry depends on the user's names/aliases.
* One user: bookmarks, topics and preferences are global (no authentication).

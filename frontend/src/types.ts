export type Article = {
  id: number; category: string; headline: string; subheading: string; content: string
  image_url: string; image_credit?: string; image_source?: string; image_status?: string
  source_name: string; source_url: string; source_country?: string; language?: string; published_at: string; event_date: string
  ai_explanation: string; detailed_summary: string; detailed_summary_basis: string
  detailed_summary_sources?: ExplanationSource[]
  is_video: boolean; is_demo: boolean; bookmarked: boolean; view_count?: number; recommendation_score?: number; recommendation_reasons?: string[]; entities?: string[]
  // --- provenance & global metadata (null/absent when the source never stated it; never guessed) ---
  publisher_domain?: string | null; provider?: string | null; via?: string | null
  country_code?: string | null; region?: string | null; language_code?: string | null
  country_source?: string | null; language_source?: string | null
  date_basis?: 'published' | 'updated' | 'provider_seen' | 'ingested' | null
  article_type?: 'report' | 'analysis' | 'opinion' | 'speculative'
  first_ingested_at?: string | null; last_ingested_at?: string | null; latest_update_at?: string | null
  event_id?: number | null
  // --- For You explanation (every reason comes from a component that contributed to the score) ---
  matched_topics?: string[]; personalized?: boolean
  recommendation_reason_details?: ReasonDetail[]
  recommendation_breakdown?: Record<string, number | string>
}
export type ReasonDetail = { code: string; text: string; topic?: string; field?: string; matched_term?: string }
export type Category = { name: string; followed: boolean }
export type Topic = {
  id: number; name: string; type: string; created_at: string
  aliases?: string[]; resolved_entity?: string | null; matching_articles?: number
  last_discovery_status?: string | null; discovery?: string
}
export type Page = 'home' | 'discover' | 'recommended' | 'search' | 'bookmarks' | 'world' | 'stories' | 'sources'

export type RegionInfo = { name: string; article_count: number; countries: string[] }
export type LanguageInfo = { code: string; name: string; article_count: number }
export type WorldResponse = {
  items: Article[]; total: number; limit: number; offset: number; has_more: boolean
  filters: Record<string, string | null>
  coverage: { articles_total: number; with_country: number; with_language: number; note: string }
}
export type RecommendationFeed = {
  mode: 'personalized' | 'recent' | 'no_matches'; personalized: boolean; items: Article[]; message: string | null
  followed_topics: Array<{ id: number; name: string; matching_articles: number; last_discovery_status: string | null }>
}
export type EventSummary = {
  id: number; title: string; category: string; first_reported_at: string; latest_update_at: string
  article_count: number; publisher_count: number; reporting_countries: string[]; mentioned_countries: string[]
  languages: string[]; image_url?: string | null
}
export type TimelineEntry = {
  article_id: number; headline: string; published_at: string; time_basis: string; time_note: string
  latest_update_at: string | null; publisher: string; publisher_domain: string | null
  country_code: string | null; language_code: string | null; source_url: string; via: string | null
  type: string; type_label: string
}
export type EventDetail = EventSummary & {
  timeline: TimelineEntry[]; publishers: Array<{ name: string; domain: string | null; country_code: string | null; reports: number }>
  label_note: string; method_note: string
}
export type ProviderHealth = {
  provider: string; enabled: boolean; configured: boolean; status: string; interval_minutes: number
  last_success_at: string | null; last_finished_at: string | null; next_due_at: string | null
  consecutive_failures: number; last_error: string | null; last_inserted: number; total_inserted: number
  sources: { tracked: number; ok: number; error: number; disabled: number }
  daily_requests_used?: number; daily_request_limit?: number
}
export type SourceHealth = {
  key: string; provider: string; label: string; status: string; http_status: number | null; last_success_at: string | null
  last_error: string | null; consecutive_failures: number; next_retry_at: string | null; last_items: number; last_inserted: number
}
export type SyncStatus = {
  running: boolean; message: string; added: number; checked: number; successful_feeds: number; total_feeds: number
  errors: string[]; last_finished_at: string | null; live_articles?: number; status?: string
}
export type SyncRunInfo = {
  id: number; status: string; trigger: string; providers: string[]; started_at: string; finished_at: string | null
  sources: { total: number; ok: number; failed: number; skipped: number }
  articles: { received: number; inserted: number; refreshed: number; duplicate_url: number; duplicate_headline: number; invalid: number }
  errors: string[]
}

export type ChatSource = {
  n: number; id?: number | null; kind: 'archive' | 'external' | 'reference'
  title: string; publisher: string; category: string; published_at?: string; url: string
  cited: boolean; layer?: string; reasons?: string[]
}
export type ChatMeta = { evidence_status?: 'sufficient' | 'limited' | 'partial' | 'none'; grounding_removed?: number; cache?: string }
export type ChatMessage = {
  id: number; role: 'user' | 'assistant'; content: string
  sources?: ChatSource[]; meta?: ChatMeta; created_at?: string; pending?: boolean
}
export type ExplanationSource = { label: string; title: string; publisher: string; url: string; kind: string; id?: number | null }
export type ExplanationResult = {
  summary: string; basis: string; sources: ExplanationSource[]; provider: string
  cached?: boolean; image_url?: string; generated_at?: string; grounding_removed?: number
}

export type Article = {
  id: number; category: string; headline: string; subheading: string; content: string
  image_url: string; image_credit?: string; image_source?: string; image_status?: string
  source_name: string; source_url: string; source_country?: string; language?: string; published_at: string; event_date: string
  ai_explanation: string; detailed_summary: string; detailed_summary_basis: string
  detailed_summary_sources?: ExplanationSource[]
  is_video: boolean; is_demo: boolean; bookmarked: boolean; view_count?: number; recommendation_score?: number; recommendation_reasons?: string[]; entities?: string[]
}
export type Category = { name: string; followed: boolean }
export type Topic = { id: number; name: string; type: string; created_at: string }
export type Page = 'home' | 'discover' | 'recommended' | 'search' | 'bookmarks'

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

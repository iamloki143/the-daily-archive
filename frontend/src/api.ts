import type { Article, Category, ChatMessage, EventDetail, EventSummary, ExplanationResult, LanguageInfo, ProviderHealth, RecommendationFeed, RegionInfo, SourceHealth, SyncRunInfo, SyncStatus, Topic, WorldResponse } from './types'

/** Relative by default (same origin; the Vite dev server and the production reverse proxy forward /api).
 *  Set VITE_API_URL at build time only if the API lives on a different origin. */
export const API: string = ((import.meta.env.VITE_API_URL as string | undefined) ?? '').trim().replace(/\/$/, '') || '/api'

export class ApiError extends Error {
  status: number
  extra: Record<string, unknown>
  constructor(message: string, status: number, extra: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.extra = extra
  }
}

/** Anonymous per-browser id: lets the server keep conversations private to this browser. */
export function clientId(): string {
  try {
    let id = localStorage.getItem('da_client_id')
    if (!id) {
      id = (crypto.randomUUID?.() ?? `${Date.now()}${Math.random().toString(16).slice(2)}`).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40)
      localStorage.setItem('da_client_id', id)
    }
    return id
  } catch {
    return 'anonymous-session-id'
  }
}

function detailMessage(detail: unknown, fallback: string): { message: string; extra: Record<string, unknown> } {
  if (typeof detail === 'string') return { message: detail, extra: {} }
  if (detail && typeof detail === 'object') {
    const d = detail as Record<string, unknown>
    return { message: typeof d.message === 'string' ? d.message : fallback, extra: d }
  }
  return { message: fallback, extra: {} }
}

export async function request<T>(path: string, init: RequestInit = {}, timeoutMs = 240000): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(`${API}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { 'X-Client-Id': clientId(), ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...(init.headers ?? {}) },
    })
    let data: unknown = null
    try { data = await res.json() } catch { /* empty body */ }
    if (!res.ok) {
      const { message, extra } = detailMessage((data as { detail?: unknown } | null)?.detail, `Request failed (${res.status}).`)
      throw new ApiError(message, res.status, extra)
    }
    return data as T
  } catch (e) {
    if (e instanceof ApiError) throw e
    if (e instanceof DOMException && e.name === 'AbortError') throw new ApiError('The request took too long. The local model may still be loading — try again.', 0)
    throw new ApiError('Could not reach the Daily Archive service. Check that the backend is running.', 0)
  } finally {
    clearTimeout(timer)
  }
}

const post = <T,>(path: string, body?: unknown, timeout?: number) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }, timeout)

export const api = {
  news: (q = '') => request<Article[]>(`/news${q}`),
  recommendations: () => request<Article[]>('/recommendations?limit=40'),
  recommendationFeed: () => request<RecommendationFeed>('/recommendations/feed?limit=40'),
  globalNews: (f: { region?: string; language?: string; category?: string; offset?: number; limit?: number }) => {
    const q = new URLSearchParams()
    if (f.region && f.region !== 'Worldwide') q.set('region', f.region)
    if (f.language) q.set('language', f.language)
    if (f.category) q.set('category', f.category)
    q.set('limit', String(f.limit ?? 24)); q.set('offset', String(f.offset ?? 0))
    return request<WorldResponse>(`/global/news?${q}`)
  },
  regions: () => request<{ regions: RegionInfo[]; unlabelled_articles: number }>('/regions'),
  languages: () => request<{ languages: LanguageInfo[]; unlabelled_articles: number }>('/languages'),
  events: (offset = 0, category = '') => request<{ items: EventSummary[]; total: number; has_more: boolean }>(`/events?limit=20&offset=${offset}${category ? `&category=${encodeURIComponent(category)}` : ''}`),
  event: (id: number) => request<EventDetail>(`/events/${id}`),
  sourcesStatus: () => request<{ provider_health: ProviderHealth[]; feeds: SourceHealth[] }>('/sources/status'),
  syncRuns: () => request<{ runs: SyncRunInfo[] }>('/sync/runs?limit=8'),
  syncStatus: () => request<SyncStatus>('/sync/status'),
  reindexRecommendations: () => post<{ indexed_articles: number; message: string }>('/recommendations/reindex'),
  article: (id: number, track = true) => request<Article>(`/news/${id}?track=${track}`),
  related: (id: number) => request<Article[]>(`/news/${id}/related`),
  search: (q: string) => request<Article[]>(`/search?q=${encodeURIComponent(q)}`),
  bookmarks: () => request<Article[]>('/bookmarks'),
  toggleBookmark: (id: number) => post<{ bookmarked: boolean }>(`/bookmarks/${id}`),
  categories: () => request<Category[]>('/categories'),
  toggleCategory: (name: string) => post(`/categories/${encodeURIComponent(name)}/follow`),
  topics: () => request<Topic[]>('/topics'),
  addTopic: (name: string, type: string, aliases: string[] = []) => post<Topic>('/topics', { name, type, aliases }),
  removeTopic: (id: number) => request(`/topics/${id}`, { method: 'DELETE' }),
  /** Starts a background sync and returns immediately; poll syncStatus() for progress. */
  sync: () => post<SyncStatus & { status: string }>('/sync', undefined, 30000),
  explain: (id: number, regenerate = false) => post<ExplanationResult>(`/news/${id}/detail`, { regenerate }),
  recoverImage: (id: number) => post<{ image_url: string; credit?: string; found: boolean }>(`/news/${id}/publisher-image`, undefined, 60000),
  chatLatest: (articleId: number) =>
    request<{ conversation: { id: number } | null; messages: ChatMessage[] }>(`/chat/article/${articleId}/latest`),
  chatSend: (body: { message: string; article_id: number; section: string; conversation_id: number | null; retry?: boolean }) =>
    post<{ conversation_id: number; user_message_id: number; message: ChatMessage }>('/chat', body),
  chatClear: (conversationId: number) => request(`/chat/conversations/${conversationId}`, { method: 'DELETE' }),
}

/** Start a sync and wait (politely polling) until the server reports it finished. Never blocks a request. */
export async function runSync(onProgress?: (message: string) => void, intervalMs = 2000, maxMs = 15 * 60 * 1000): Promise<SyncStatus> {
  const started = await api.sync()
  if (started.status === 'already_running') onProgress?.('A sync is already running…')
  const deadline = Date.now() + maxMs
  let status = await api.syncStatus()
  while (status.running && Date.now() < deadline) {
    onProgress?.(status.message || 'Syncing…')
    await new Promise(r => setTimeout(r, intervalMs))
    status = await api.syncStatus()
  }
  return status
}

import type { Article, Category, ChatMessage, ExplanationResult, Topic } from './types'

export const API: string = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000/api'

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
  reindexRecommendations: () => post<{ indexed_articles: number; message: string }>('/recommendations/reindex'),
  article: (id: number, track = true) => request<Article>(`/news/${id}?track=${track}`),
  related: (id: number) => request<Article[]>(`/news/${id}/related`),
  search: (q: string) => request<Article[]>(`/search?q=${encodeURIComponent(q)}`),
  bookmarks: () => request<Article[]>('/bookmarks'),
  toggleBookmark: (id: number) => post<{ bookmarked: boolean }>(`/bookmarks/${id}`),
  categories: () => request<Category[]>('/categories'),
  toggleCategory: (name: string) => post(`/categories/${encodeURIComponent(name)}/follow`),
  topics: () => request<Topic[]>('/topics'),
  addTopic: (name: string, type: string) => post<Topic>('/topics', { name, type }),
  removeTopic: (id: number) => request(`/topics/${id}`, { method: 'DELETE' }),
  sync: () => post<{ message?: string }>('/sync', undefined, 120000),
  explain: (id: number, regenerate = false) => post<ExplanationResult>(`/news/${id}/detail`, { regenerate }),
  recoverImage: (id: number) => post<{ image_url: string; credit?: string; found: boolean }>(`/news/${id}/publisher-image`, undefined, 60000),
  chatLatest: (articleId: number) =>
    request<{ conversation: { id: number } | null; messages: ChatMessage[] }>(`/chat/article/${articleId}/latest`),
  chatSend: (body: { message: string; article_id: number; section: string; conversation_id: number | null; retry?: boolean }) =>
    post<{ conversation_id: number; user_message_id: number; message: ChatMessage }>('/chat', body),
  chatClear: (conversationId: number) => request(`/chat/conversations/${conversationId}`, { method: 'DELETE' }),
}

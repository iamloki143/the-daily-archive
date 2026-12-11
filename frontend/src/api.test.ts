import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API, ApiError, api, runSync } from './api'
import error422 from './test/contract/error_422.json'
import syncStatus from './test/contract/sync_status.json'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('api client', () => {
  const fetchMock = vi.fn()
  beforeEach(() => { vi.stubGlobal('fetch', fetchMock); fetchMock.mockReset() })
  afterEach(() => vi.unstubAllGlobals())

  it('talks to a relative /api by default (no hard-coded localhost in the bundle)', () => {
    expect(API).toBe('/api')
  })

  it('turns the backend error shape {detail, code} into an ApiError with the readable message', async () => {
    fetchMock.mockResolvedValue(json(error422, 422))
    await expect(api.globalNews({ region: 'Atlantis' })).rejects.toMatchObject({ name: 'Error', status: 422, message: expect.stringContaining("Unknown region 'Atlantis'") })
    await expect(api.globalNews({})).rejects.toBeInstanceOf(ApiError)
  })

  it('reports an unreachable backend plainly instead of throwing a raw TypeError', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api.regions()).rejects.toMatchObject({ status: 0, message: expect.stringContaining('Could not reach') })
  })

  it('builds world-desk queries: Worldwide means "no region filter", pagination is explicit', async () => {
    fetchMock.mockResolvedValue(json({ items: [], total: 0, limit: 24, offset: 0, has_more: false, filters: {}, coverage: {} }))
    await api.globalNews({ region: 'Worldwide', language: 'es', category: 'Business', offset: 48 })
    const url = String(fetchMock.mock.calls[0][0])
    expect(url).toMatch(/^\/api\/global\/news\?/)
    expect(url).toContain('language=es'); expect(url).toContain('category=Business'); expect(url).toContain('offset=48'); expect(url).not.toContain('region=')
  })

  it('sends aliases when following a topic', async () => {
    fetchMock.mockResolvedValue(json({ id: 1, name: 'Delhi' }))
    await api.addTopic('Delhi', 'Other', ['New Delhi'])
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ name: 'Delhi', type: 'Other', aliases: ['New Delhi'] })
  })

  it('runSync starts a background sync and polls until the server says it finished (never one long request)', async () => {
    const calls: string[] = []
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? 'GET'} ${url}`)
      if (url.endsWith('/sync')) return json({ ...syncStatus, status: 'started', running: true })
      const polls = calls.filter(c => c.endsWith('/sync/status')).length
      return json({ ...syncStatus, running: polls < 3, message: polls < 3 ? 'Sync in progress' : 'Last run: 5 new stories' })
    })
    const progress: string[] = []
    const done = await runSync(m => progress.push(m), 1)
    expect(done.running).toBe(false)
    expect(calls[0]).toBe('POST /api/sync')
    expect(calls.filter(c => c.endsWith('/sync/status')).length).toBe(3)
    expect(progress).toContain('Sync in progress')
  })
})

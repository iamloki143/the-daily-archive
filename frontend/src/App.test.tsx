import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import feed from './test/contract/recommendation_feed.json'
import world from './test/contract/global_news.json'
import regions from './test/contract/regions.json'
import languages from './test/contract/languages.json'
import events from './test/contract/events.json'
import topicCreated from './test/contract/topic_created.json'
import syncStatus from './test/contract/sync_status.json'
import sourcesStatus from './test/contract/sources_status.json'
import syncRuns from './test/contract/sync_runs.json'
import { art } from './test/fixtures'

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } })
type Handler = (url: URL, init?: RequestInit) => Response | Promise<Response> | undefined
let overrides: Handler[] = []
const requests: string[] = []

const CATEGORIES = [{ name: 'World Politics', followed: true }, { name: 'Technology', followed: true }]

function route(url: URL, init?: RequestInit): Response {
  for (const h of overrides) { const r = h(url, init); if (r) return r as Response }
  const p = url.pathname.replace(/^\/api/, '')
  const method = init?.method ?? 'GET'
  if (p === '/news') return json([art(1, { category: 'World Politics', headline: 'Front page story' })])
  if (p === '/categories') return json(CATEGORIES)
  if (p === '/topics' && method === 'GET') return json([])
  if (p === '/topics' && method === 'POST') return json(topicCreated)
  if (p === '/recommendations/feed') return json(feed)
  if (p === '/global/news') return json(world)
  if (p === '/regions') return json(regions)
  if (p === '/languages') return json(languages)
  if (p === '/events') return json(events)
  if (p === '/sources/status') return json(sourcesStatus)
  if (p === '/sync/runs') return json(syncRuns)
  if (p === '/sync' && method === 'POST') return json({ ...syncStatus, status: 'started', running: true })
  if (p === '/sync/status') return json({ ...syncStatus, running: false, message: 'Last run: 3 new stories' })
  return json({ detail: `unexpected ${method} ${p}`, code: 'not_found' }, 404)
}

beforeEach(() => {
  overrides = []; requests.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://app.test'); requests.push(`${init?.method ?? 'GET'} ${url.pathname}${url.search}`)
    return route(url, init)
  }))
  vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined)
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('App integration (real API payloads, mocked network)', () => {
  it('loads the front page and offers the global desk, developing stories and source health', async () => {
    render(<App />)
    expect(await screen.findByText('Front page story')).toBeInTheDocument()
    const nav = screen.getByRole('navigation')
    for (const label of ['Your Paper', 'For You', 'All News', 'World Desk', 'Developing', 'Search', 'Bookmarks', 'Sources'])
      expect(within(nav).getByRole('button', { name: label })).toBeInTheDocument()
    expect(requests.every(r => r.includes('/api/'))).toBe(true)          // relative /api everywhere
  })

  it('following a topic sends aliases, tells the user how many stories already match, and refreshes the feed', async () => {
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('Front page story')
    await user.type(screen.getByLabelText('Topic to follow'), 'Delhi')
    await user.type(screen.getByLabelText('Alternative names for this topic'), 'New Delhi, NCR')
    await user.click(screen.getByRole('button', { name: '+ FOLLOW' }))
    const post = requests.find(r => r === 'POST /api/topics')
    expect(post).toBeTruthy()
    const body = JSON.parse(((fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.find(c => c[1]?.method === 'POST' && String(c[0]).endsWith('/topics')) as [string, RequestInit])[1].body as string)
    expect(body).toEqual({ name: 'Delhi', type: 'Team', aliases: ['New Delhi', 'NCR'] })
    expect(await screen.findByRole('status')).toHaveTextContent(/already match/)
  })

  it('For You shows why each story is recommended, using the backend explanations verbatim', async () => {
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('Front page story')
    await user.click(screen.getByRole('button', { name: 'For You' }))
    const items = (feed as unknown as { items: Array<{ headline: string; recommendation_reasons: string[] }> }).items
    expect(await screen.findByText(items[0].headline)).toBeInTheDocument()
    expect(screen.getAllByText(items[0].recommendation_reasons[0]).length).toBeGreaterThan(0)
  })

  it('For You explains an empty feed using the server message (no matches yet) instead of a blank page', async () => {
    const user = userEvent.setup()
    overrides.push(url => url.pathname.endsWith('/recommendations/feed')
      ? json({ ...feed, mode: 'no_matches', items: [], message: 'No stored stories mention your followed topics yet. New stories are searched for and matched automatically.' }) : undefined)
    render(<App />)
    await screen.findByText('Front page story')
    await user.click(screen.getByRole('button', { name: 'For You' }))
    expect(await screen.findByText('Nothing to recommend yet.')).toBeInTheDocument()
    expect(screen.getByText(/mention your followed topics yet/)).toBeInTheDocument()
  })

  it('a failing provider-status endpoint never crashes the app; other pages keep working', async () => {
    const user = userEvent.setup()
    overrides.push(url => url.pathname.endsWith('/sources/status') ? json({ detail: 'Internal server error. Check the server log.', code: 'internal_error' }, 500) : undefined)
    render(<App />)
    await screen.findByText('Front page story')
    await user.click(screen.getByRole('button', { name: 'Sources' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Internal server error')
    await user.click(screen.getByRole('button', { name: 'World Desk' }))
    expect(await screen.findByTestId('world-desk')).toBeInTheDocument()
    expect(await screen.findByText((world as unknown as { items: Array<{ headline: string }> }).items[0].headline)).toBeInTheDocument()
  })

  it('SYNC NEWS starts a background sync, shows progress, then the server-reported result (never one blocking request)', async () => {
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('Front page story')
    await user.click(screen.getByRole('button', { name: /SYNC NEWS/ }))
    await waitFor(() => expect(screen.getByText('Last run: 3 new stories')).toBeInTheDocument(), { timeout: 5000 })
    expect(requests.indexOf('POST /api/sync')).toBeGreaterThan(-1)
    expect(requests.some(r => r.endsWith('/api/sync/status'))).toBe(true)
  })

  it('opening Developing shows events from the backend and the backend-provided title', async () => {
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('Front page story')
    await user.click(screen.getByRole('button', { name: 'Developing' }))
    const first = (events as unknown as { items: Array<{ title: string }> }).items[0]
    expect(await screen.findByRole('button', { name: new RegExp(first.title) })).toBeInTheDocument()
  })
})

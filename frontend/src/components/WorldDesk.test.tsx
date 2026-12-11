import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import WorldDesk from './WorldDesk'
import { ApiError } from '../api'
import worldFixture from '../test/contract/global_news.json'
import regionsFixture from '../test/contract/regions.json'
import languagesFixture from '../test/contract/languages.json'
import type { WorldResponse } from '../types'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { globalNews: vi.fn(), regions: vi.fn(), languages: vi.fn(), toggleBookmark: vi.fn(), recoverImage: vi.fn().mockResolvedValue({ found: false, image_url: '' }) } }
})
import { api } from '../api'
const m = api as unknown as Record<'globalNews' | 'regions' | 'languages' | 'toggleBookmark', ReturnType<typeof vi.fn>>
const world = worldFixture as unknown as WorldResponse

beforeEach(() => {
  vi.clearAllMocks()
  m.regions.mockResolvedValue(regionsFixture); m.languages.mockResolvedValue(languagesFixture)
  m.globalNews.mockResolvedValue(world)
})

describe('WorldDesk', () => {
  it('renders the real backend payload: headline, publisher, country and language tags, and the coverage note', async () => {
    render(<WorldDesk onOpen={() => undefined} />)
    expect(await screen.findByText(world.items[0].headline)).toBeInTheDocument()
    expect(screen.getByText(/stories$/i, { selector: 'span' })).toHaveTextContent(`${world.total} STORIES`)
    expect(screen.getAllByTitle(/Country of the publisher/).length).toBeGreaterThan(0)
    expect(screen.getByText(world.coverage.note)).toBeInTheDocument()
    expect(m.globalNews).toHaveBeenCalledWith(expect.objectContaining({ region: 'Worldwide', offset: 0 }))
  })

  it('has every requested region filter and applies it', async () => {
    const user = userEvent.setup()
    render(<WorldDesk onOpen={() => undefined} />)
    await screen.findByText(world.items[0].headline)
    const group = screen.getByRole('group', { name: 'Region' })
    for (const r of ['Worldwide', 'Asia', 'Europe', 'North America', 'South America', 'Africa', 'Middle East', 'Oceania', 'India'])
      expect(within(group).getByRole('button', { name: new RegExp(`^${r}`) })).toBeInTheDocument()
    await user.click(within(group).getByRole('button', { name: /^Asia/ }))
    await waitFor(() => expect(m.globalNews).toHaveBeenLastCalledWith(expect.objectContaining({ region: 'Asia', offset: 0 })))
    expect(within(group).getByRole('button', { name: /^Asia/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('applies the language and desk filters', async () => {
    const user = userEvent.setup()
    render(<WorldDesk onOpen={() => undefined} />)
    await screen.findByText(world.items[0].headline)
    const code = (languagesFixture as { languages: Array<{ code: string }> }).languages[0].code
    await user.selectOptions(screen.getByLabelText('Language'), code)
    await waitFor(() => expect(m.globalNews).toHaveBeenLastCalledWith(expect.objectContaining({ language: code })))
    await user.selectOptions(screen.getByLabelText('Desk'), 'Business')
    await waitFor(() => expect(m.globalNews).toHaveBeenLastCalledWith(expect.objectContaining({ category: 'Business', language: code })))
  })

  it('loads more stories by appending the next page', async () => {
    const user = userEvent.setup()
    const second = { ...world, offset: 5, has_more: false, items: world.items.map(a => ({ ...a, id: a.id + 1000, headline: `Page two: ${a.headline}` })) }
    m.globalNews.mockResolvedValueOnce({ ...world, has_more: true }).mockResolvedValueOnce(second)
    render(<WorldDesk onOpen={() => undefined} />)
    await screen.findByText(world.items[0].headline)
    await user.click(screen.getByRole('button', { name: /LOAD MORE/ }))
    expect(await screen.findByText(`Page two: ${world.items[0].headline}`)).toBeInTheDocument()
    expect(screen.getByText(world.items[0].headline)).toBeInTheDocument()
    expect(m.globalNews).toHaveBeenLastCalledWith(expect.objectContaining({ offset: world.items.length }))
    expect(screen.queryByRole('button', { name: /LOAD MORE/ })).not.toBeInTheDocument()
  })

  it('shows an honest empty state and a retryable error state instead of crashing', async () => {
    const user = userEvent.setup()
    m.globalNews.mockResolvedValueOnce({ ...world, items: [], total: 0, has_more: false })
    const { unmount } = render(<WorldDesk onOpen={() => undefined} />)
    expect(await screen.findByText('Nothing here yet.')).toBeInTheDocument()
    expect(screen.getByText(/not guessed into a region/)).toBeInTheDocument()
    unmount()
    m.globalNews.mockRejectedValueOnce(new ApiError('Could not reach the Daily Archive service.', 0)).mockResolvedValueOnce(world)
    render(<WorldDesk onOpen={() => undefined} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the Daily Archive service.')
    await user.click(screen.getByRole('button', { name: 'TRY AGAIN' }))
    expect(await screen.findByText(world.items[0].headline)).toBeInTheDocument()
  })

  it('keeps working when the region/language lists fail to load', async () => {
    m.regions.mockRejectedValue(new Error('x')); m.languages.mockRejectedValue(new Error('x'))
    render(<WorldDesk onOpen={() => undefined} />)
    expect(await screen.findByText(world.items[0].headline)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Africa/ })).toBeInTheDocument()       // built-in fallback list
  })

  it('ignores a slow answer that arrives after a newer filter choice', async () => {
    const user = userEvent.setup()
    let release: (v: WorldResponse) => void = () => undefined
    m.globalNews.mockImplementationOnce(() => new Promise<WorldResponse>(r => { release = r }))
    m.globalNews.mockResolvedValueOnce({ ...world, items: world.items.map(a => ({ ...a, headline: `Asia: ${a.headline}` })) })
    render(<WorldDesk onOpen={() => undefined} />)
    await user.click(await screen.findByRole('button', { name: /^Asia/ }))
    expect(await screen.findByText(`Asia: ${world.items[0].headline}`)).toBeInTheDocument()
    release({ ...world, items: world.items.map(a => ({ ...a, headline: `STALE ${a.headline}` })) })
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByText(/STALE/)).not.toBeInTheDocument()
  })
})

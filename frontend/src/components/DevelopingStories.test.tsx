import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import DevelopingStories from './DevelopingStories'
import eventsFixture from '../test/contract/events.json'
import detailFixture from '../test/contract/event_detail.json'
import type { EventDetail } from '../types'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { events: vi.fn(), event: vi.fn(), recoverImage: vi.fn().mockResolvedValue({ found: false, image_url: '' }) } }
})
import { api } from '../api'
const m = api as unknown as Record<'events' | 'event', ReturnType<typeof vi.fn>>
const detail = detailFixture as unknown as EventDetail

function Host({ onOpenArticle = () => undefined }: { onOpenArticle?: (id: number) => void }) {
  const [id, setId] = useState<number | null>(null)
  return <DevelopingStories eventId={id} onSelect={setId} onOpenArticle={onOpenArticle} />
}
beforeEach(() => { vi.clearAllMocks(); m.events.mockResolvedValue(eventsFixture); m.event.mockResolvedValue(detailFixture) })

describe('DevelopingStories', () => {
  it('lists events with report/publisher counts and opens a chronological, attributed timeline', async () => {
    const user = userEvent.setup()
    render(<Host />)
    const card = await screen.findByRole('button', { name: new RegExp(detail.title) })
    expect(card).toHaveTextContent(`${detail.article_count} reports · ${detail.publisher_count} publishers`)
    await user.click(card)
    const timeline = await screen.findByRole('list', { name: 'Timeline of reports' })
    const rows = within(timeline).getAllByRole('listitem')
    expect(rows).toHaveLength(detail.timeline.length)
    detail.timeline.forEach((t, i) => {
      expect(rows[i]).toHaveTextContent(t.publisher)
      expect(rows[i]).toHaveTextContent(t.headline)
      expect(within(rows[i]).getByRole('link', { name: /ORIGINAL REPORT/ })).toHaveAttribute('href', t.source_url)
    })
    const times = detail.timeline.map(t => t.published_at)
    expect([...times].sort()).toEqual(times)                                             // oldest first
    expect(screen.getByText(/not fact-checking/)).toBeInTheDocument()                    // labels are explicitly heuristics
    expect(screen.getAllByText(/Reported|Analysis|Opinion|Unconfirmed/).length).toBeGreaterThan(0)
  })

  it('opens an individual report inside the archive and can go back', async () => {
    const user = userEvent.setup()
    const open = vi.fn()
    render(<Host onOpenArticle={open} />)
    await user.click(await screen.findByRole('button', { name: new RegExp(detail.title) }))
    await user.click(await screen.findByRole('link', { name: detail.timeline[1].headline }))
    expect(open).toHaveBeenCalledWith(detail.timeline[1].article_id)
    await user.click(screen.getByRole('button', { name: /ALL DEVELOPING STORIES/ }))
    expect(await screen.findByTestId('developing-stories')).toBeInTheDocument()
  })

  it('explains the empty state and recovers from load errors', async () => {
    const user = userEvent.setup()
    m.events.mockResolvedValueOnce({ items: [], total: 0, has_more: false })
    const { unmount } = render(<Host />)
    expect(await screen.findByText('No developing stories yet.')).toBeInTheDocument()
    unmount()
    m.events.mockRejectedValueOnce(new Error('Server unavailable')).mockResolvedValueOnce(eventsFixture)
    render(<Host />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Server unavailable')
    await user.click(screen.getByRole('button', { name: 'TRY AGAIN' }))
    expect(await screen.findByRole('button', { name: new RegExp(detail.title) })).toBeInTheDocument()
  })

  it('shows an error (not a blank page) when one story cannot be opened', async () => {
    const user = userEvent.setup()
    m.event.mockRejectedValue(new Error('Developing story not found'))
    render(<Host />)
    await user.click(await screen.findByRole('button', { name: new RegExp(detail.title) }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Developing story not found')
  })
})

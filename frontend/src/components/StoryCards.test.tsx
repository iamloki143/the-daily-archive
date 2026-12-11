import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { FrontPage } from './StoryCards'
import feed from '../test/contract/recommendation_feed.json'
import { art } from '../test/fixtures'
import type { Article } from '../types'

describe('story cards', () => {
  it('shows the real recommendation reasons produced by the backend', () => {
    const items = (feed as unknown as { items: Article[] }).items
    render(<FrontPage articles={items} onOpen={() => undefined} onBookmark={() => undefined} grouped={false} />)
    const reasons = items.flatMap(a => (a.recommendation_reasons ?? []).slice(0, 2))
    expect(reasons.length).toBeGreaterThan(0)
    for (const r of new Set(reasons)) expect(screen.getAllByText(r).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('list', { name: 'Why you are seeing this story' }).length).toBeGreaterThan(0)
  })

  it('shows country and language only when the source stated them, and flags approximate dates', () => {
    render(<FrontPage articles={[
      art(1, { country_code: 'JP', language_code: 'ja', date_basis: 'published' }),
      art(2, { country_code: null, language_code: null, date_basis: 'provider_seen', headline: 'Second' }),
    ]} onOpen={() => undefined} onBookmark={() => undefined} />)
    expect(screen.getByText('JP')).toBeInTheDocument()
    expect(screen.getByText('JA')).toBeInTheDocument()
    expect(screen.getAllByText(/first seen/)).toHaveLength(1)          // only the provider_seen story
    expect(screen.queryAllByTitle(/Country of the publisher/)).toHaveLength(1)
  })

  it('renders no reason list for non-personalised stories', () => {
    render(<FrontPage articles={[art(1)]} onOpen={() => undefined} onBookmark={() => undefined} />)
    expect(screen.queryByRole('list', { name: 'Why you are seeing this story' })).not.toBeInTheDocument()
  })
})

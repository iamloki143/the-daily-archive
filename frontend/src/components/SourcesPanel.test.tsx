import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import SourcesPanel from './SourcesPanel'
import status from '../test/contract/sources_status.json'
import runs from '../test/contract/sync_runs.json'
import type { ProviderHealth, SourceHealth } from '../types'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { sourcesStatus: vi.fn(), syncRuns: vi.fn() } }
})
import { api } from '../api'
const m = api as unknown as Record<'sourcesStatus' | 'syncRuns', ReturnType<typeof vi.fn>>
beforeEach(() => { vi.clearAllMocks(); m.sourcesStatus.mockResolvedValue(status); m.syncRuns.mockResolvedValue(runs) })

describe('SourcesPanel', () => {
  it('shows every provider from the real status payload, and NewsData as optional/unconfigured', async () => {
    render(<SourcesPanel />)
    expect(await screen.findByText('GDELT global index')).toBeInTheDocument()
    expect(screen.getByText('Publisher RSS feeds')).toBeInTheDocument()
    const nd = screen.getByText('NewsData.io (optional)').closest('.provider-card') as HTMLElement
    expect(within(nd).getByText('NOT CONFIGURED')).toBeInTheDocument()
    expect(within(nd).getByText('Not configured (optional)')).toBeInTheDocument()
  })

  it('lists failing sources with the HTTP status and error - they are never shown as healthy', async () => {
    const providers = (status as unknown as { provider_health: ProviderHealth[] }).provider_health
    const bad: SourceHealth = { key: 'rss:x', provider: 'rss', label: 'NHK World', status: 'disabled', http_status: 404, last_success_at: null,
      last_error: 'HTTP 404', consecutive_failures: 5, next_retry_at: '2026-12-11T00:00:00+00:00', last_items: 0, last_inserted: 0 }
    m.sourcesStatus.mockResolvedValue({ provider_health: providers, feeds: [bad] })
    render(<SourcesPanel />)
    const item = (await screen.findByText('NHK World')).closest('li') as HTMLElement
    expect(item).toHaveTextContent('DISABLED'); expect(item).toHaveTextContent('HTTP 404')
    expect(screen.getByText('SOURCES NEEDING ATTENTION')).toBeInTheDocument()
  })

  it('degrades to an error message when the status endpoint fails', async () => {
    m.sourcesStatus.mockRejectedValue(new Error('Server error'))
    render(<SourcesPanel />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Server error')
  })
})

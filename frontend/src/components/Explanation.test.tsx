import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Explanation from './Explanation'
import { ApiError } from '../api'
import { art } from '../test/fixtures'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { explain: vi.fn() } }
})
import { api } from '../api'
const explain = (api as unknown as { explain: ReturnType<typeof vi.fn> }).explain
beforeEach(() => vi.clearAllMocks())

describe('Explanation', () => {
  it('renders sectioned markdown, publisher sources and basis; regenerate asks the server again', async () => {
    explain.mockResolvedValue({ summary: '## What happened?\nA match was delayed.\n\n## Why does it matter?\nIt may affect fans.', basis: 'RSS excerpt only', provider: 'ollama',
      sources: [{ label: 'Publisher report', title: 'Headline number 1', publisher: 'BBC Sport', url: 'https://publisher.example.com/1', kind: 'publisher' }] })
    const user = userEvent.setup()
    render(<Explanation article={art(1)} />)
    await user.click(screen.getByRole('button', { name: 'EXPLAIN THIS STORY' }))
    expect(await screen.findByRole('heading', { name: 'What happened?' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Why does it matter?' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Headline number 1/ })).toHaveAttribute('href', 'https://publisher.example.com/1')
    expect(screen.getByText(/RSS EXCERPT ONLY/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /REGENERATE/ }))
    expect(explain).toHaveBeenLastCalledWith(1, true)
  })

  it('shows a useful message (no invented text) when material is insufficient', async () => {
    explain.mockRejectedValue(new ApiError('The publisher feed supplied only a headline for this story.', 422))
    const user = userEvent.setup()
    render(<Explanation article={art(1)} />)
    await user.click(screen.getByRole('button', { name: 'EXPLAIN THIS STORY' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('only a headline')
  })

  it('shows a saved explanation without calling the model', () => {
    render(<Explanation article={art(1, { detailed_summary: '## What happened?\nSaved text.', detailed_summary_basis: 'full publisher page' })} />)
    expect(screen.getByText('Saved text.')).toBeInTheDocument()
    expect(explain).not.toHaveBeenCalled()
  })
})

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Companion from './Companion'
import { ApiError } from '../api'
import { art } from '../test/fixtures'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { chatLatest: vi.fn(), chatSend: vi.fn(), chatClear: vi.fn() } }
})
import { api } from '../api'
const mocked = api as unknown as { chatLatest: ReturnType<typeof vi.fn>; chatSend: ReturnType<typeof vi.fn>; chatClear: ReturnType<typeof vi.fn> }

const answer = {
  conversation_id: 7, user_message_id: 1,
  message: {
    id: 2, role: 'assistant' as const, content: '**From the sources:** United were delayed by a fan blockade [1].',
    meta: { evidence_status: 'limited' as const, grounding_removed: 1 },
    sources: [
      { n: 1, id: 5, kind: 'archive' as const, title: 'Man Utd v Coventry delayed', publisher: 'BBC Sport', category: 'Football', published_at: '2026-12-05T20:00:00+00:00', url: 'https://publisher.example.com/5', cited: true },
      { n: 2, id: null, kind: 'external' as const, title: 'Outside report', publisher: 'Reuters', category: 'External news', url: 'https://reuters.example.com/x', cited: false },
    ],
  },
}

beforeEach(() => { vi.clearAllMocks(); mocked.chatLatest.mockResolvedValue({ conversation: null, messages: [] }) })

describe('Companion', () => {
  it('renders ONE heading and starter questions for a new conversation', async () => {
    render(<Companion article={art(1)} />)
    expect(await screen.findByText(/Compare the clubs/)).toBeInTheDocument()
    expect(screen.getAllByText('ASK THE DAILY ARCHIVE')).toHaveLength(1)
  })

  it('restores a previous conversation for the article, in order', async () => {
    mocked.chatLatest.mockResolvedValue({ conversation: { id: 3 }, messages: [
      { id: 1, role: 'user', content: 'First question' }, { id: 2, role: 'assistant', content: 'First answer text', sources: [] }] })
    render(<Companion article={art(1)} />)
    const first = await screen.findByText('First question')
    const second = screen.getByText('First answer text')
    expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('Enter sends, Shift+Enter inserts a newline', async () => {
    mocked.chatSend.mockResolvedValue(answer)
    const user = userEvent.setup()
    render(<Companion article={art(1)} />)
    const box = await screen.findByLabelText('Your question')
    await user.type(box, 'line one{Shift>}{Enter}{/Shift}line two')
    expect(mocked.chatSend).not.toHaveBeenCalled()
    expect((box as HTMLTextAreaElement).value).toBe('line one\nline two')
    await user.type(box, '{Enter}')
    await waitFor(() => expect(mocked.chatSend).toHaveBeenCalledTimes(1))
    expect(mocked.chatSend.mock.calls[0][0]).toMatchObject({ message: 'line one\nline two', article_id: 1, section: 'Football', conversation_id: null })
  })

  it('shows the answer, citation, cited sources with internal + publisher links, and caveats', async () => {
    mocked.chatSend.mockResolvedValue(answer)
    const user = userEvent.setup()
    const open = vi.fn()
    render(<Companion article={art(1)} onOpenArticle={open} />)
    await user.type(await screen.findByLabelText('Your question'), 'Why?{Enter}')
    expect(await screen.findByText(/fan blockade/)).toBeInTheDocument()
    expect(screen.getByText('SOURCES USED')).toBeInTheDocument()
    const internal = screen.getByRole('link', { name: 'Man Utd v Coventry delayed' })
    expect(internal).toHaveAttribute('href', '/?article=5')
    await user.click(internal)
    expect(open).toHaveBeenCalledWith(5)
    expect(screen.getByRole('link', { name: /Open original report: Man Utd/ })).toHaveAttribute('href', 'https://publisher.example.com/5')
    expect(screen.getByText(/ALSO RETRIEVED/)).toBeInTheDocument()
    expect(screen.getByText(/Limited coverage in your archive/)).toBeInTheDocument()
    expect(screen.getByText(/statements were removed/)).toBeInTheDocument()
  })

  it('shows an error with Retry that re-answers without duplicating the question', async () => {
    mocked.chatSend.mockRejectedValueOnce(new ApiError('Could not reach Ollama.', 503, { conversation_id: 9 })).mockResolvedValueOnce(answer)
    const user = userEvent.setup()
    render(<Companion article={art(1)} />)
    await user.type(await screen.findByLabelText('Your question'), 'Why?{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach Ollama.')
    await user.click(screen.getByRole('button', { name: /RETRY/ }))
    await waitFor(() => expect(mocked.chatSend).toHaveBeenCalledTimes(2))
    expect(mocked.chatSend.mock.calls[1][0]).toMatchObject({ retry: true, conversation_id: 9 })
    expect(await screen.findByText(/fan blockade/)).toBeInTheDocument()
    expect(screen.getAllByText('Why?')).toHaveLength(1)
  })

  it('disables sending while busy and shows a loading indicator', async () => {
    let resolve!: (v: typeof answer) => void
    mocked.chatSend.mockReturnValue(new Promise(r => { resolve = r }))
    const user = userEvent.setup()
    render(<Companion article={art(1)} />)
    await user.type(await screen.findByLabelText('Your question'), 'Why?{Enter}')
    expect(await screen.findByRole('status')).toHaveTextContent(/Searching your newspaper/)
    expect(screen.getByRole('button', { name: 'ASK' })).toBeDisabled()
    resolve(answer)
    await screen.findByText(/fan blockade/)
  })

  it('clears the conversation after confirmation and collapses/expands', async () => {
    mocked.chatLatest.mockResolvedValue({ conversation: { id: 3 }, messages: [{ id: 1, role: 'user', content: 'Old question' }] })
    mocked.chatClear.mockResolvedValue({})
    const user = userEvent.setup()
    render(<Companion article={art(1)} />)
    await screen.findByText('Old question')
    await user.click(screen.getByRole('button', { name: /CLEAR CONVERSATION/ }))
    await user.click(screen.getByRole('button', { name: /YES, CLEAR/ }))
    expect(mocked.chatClear).toHaveBeenCalledWith(3)
    await waitFor(() => expect(screen.queryByText('Old question')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: /COLLAPSE/ }))
    expect(screen.queryByLabelText('Your question')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /EXPAND/ }))
    expect(screen.getByLabelText('Your question')).toBeInTheDocument()
  })
})

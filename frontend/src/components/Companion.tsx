import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronUp, MessageCircle, RefreshCw, RotateCcw, Send, Trash2 } from 'lucide-react'
import { api, ApiError } from '../api'
import { shortDate } from '../format'
import { renderMarkdown } from '../markdown'
import type { Article, ChatMessage, ChatSource } from '../types'

const STARTERS: Record<string, string[]> = {
  Football: ['What is the background to this story?', 'Compare the clubs or teams involved', 'Explain the key terms for me'],
  Technology: ['Why does this matter?', 'Compare the companies involved', 'What events led to this?'],
  'Indian Politics': ['What events led to this decision?', 'Explain the background of this controversy', 'How does it compare with the previous policy?'],
  'World Politics': ['What events led to this?', 'Explain the background', 'Find related articles'],
}
const DEFAULT_STARTERS = ['What is the background to this story?', 'Why does this matter?', 'Find related articles']

type Props = { article: Article; onOpenArticle?: (id: number) => void; defaultOpen?: boolean }

function SourceRow({ s, prefix, onOpenArticle }: { s: ChatSource; prefix: string; onOpenArticle?: (id: number) => void }) {
  const meta = [s.publisher, s.category, s.published_at ? shortDate(s.published_at) : ''].filter(Boolean).join(' · ')
  const internal = s.kind === 'archive' && s.id
  return (
    <li id={`${prefix}-${s.n}`} className={s.cited ? 'cited' : ''}>
      <span className="src-n">{s.n}</span>
      <span className="src-body">
        {internal && onOpenArticle
          ? <a href={`/?article=${s.id}`} onClick={e => { e.preventDefault(); onOpenArticle(s.id as number) }}>{s.title}</a>
          : <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>}
        <small>{meta}{s.kind === 'external' ? ' · new information' : s.kind === 'reference' ? ' · reference' : ''}</small>
      </span>
      {s.url && <a className="src-ext" href={s.url} target="_blank" rel="noreferrer" aria-label={`Open original report: ${s.title}`}>↗</a>}
    </li>
  )
}

function Sources({ sources, prefix, onOpenArticle }: { sources: ChatSource[]; prefix: string; onOpenArticle?: (id: number) => void }) {
  const cited = sources.filter(s => s.cited)
  const rest = sources.filter(s => !s.cited)
  return (
    <div className="cmp-sources">
      {cited.length > 0 && <><b>SOURCES USED</b><ol>{cited.map(s => <SourceRow key={s.n} s={s} prefix={prefix} onOpenArticle={onOpenArticle} />)}</ol></>}
      {rest.length > 0 && (
        <details><summary>{cited.length ? 'ALSO RETRIEVED' : 'RETRIEVED, NOT CITED'} ({rest.length})</summary>
          <ol>{rest.map(s => <SourceRow key={s.n} s={s} prefix={prefix} onOpenArticle={onOpenArticle} />)}</ol></details>
      )}
    </div>
  )
}

const EVIDENCE_NOTE: Record<string, string> = {
  limited: 'Limited coverage in your archive — treat this answer as partial.',
  partial: 'Related stories were found, but not enough to answer reliably.',
  none: 'No reliable coverage was found.',
}

export default function Companion({ article, onOpenArticle, defaultOpen = true }: Props) {
  const [open, setOpen] = useState(defaultOpen)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ message: string; canRetry: boolean } | null>(null)
  const [confirmClear, setConfirmClear] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // Restore the previous conversation for THIS article.
  useEffect(() => {
    let live = true
    setMessages([]); setConversationId(null); setError(null); setLoaded(false)
    api.chatLatest(article.id).then(d => {
      if (!live) return
      if (d.conversation) { setConversationId(d.conversation.id); setMessages(d.messages) }
    }).catch(() => { /* a fresh conversation is fine */ }).finally(() => live && setLoaded(true))
    return () => { live = false }
  }, [article.id])

  useEffect(() => { endRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' }) }, [messages, busy, error])

  const send = useCallback(async (text: string, retry = false) => {
    const message = text.trim()
    if ((!message && !retry) || busy) return
    setBusy(true); setError(null)
    if (!retry) setMessages(old => [...old, { id: -Date.now(), role: 'user', content: message, pending: true }])
    try {
      const d = await api.chatSend({ message: retry ? '' : message, article_id: article.id, section: article.category, conversation_id: conversationId, retry })
      setConversationId(d.conversation_id)
      setMessages(old => [...old.map(m => (m.pending ? { ...m, pending: false } : m)), d.message])
    } catch (e) {
      const err = e instanceof ApiError ? e : null
      const cid = typeof err?.extra.conversation_id === 'number' ? err.extra.conversation_id : conversationId
      if (cid) setConversationId(cid)
      setError({ message: err?.message ?? 'The AI News Companion could not answer.', canRetry: !!cid || !retry })
    } finally {
      setBusy(false)
    }
  }, [article.id, article.category, busy, conversationId])

  const submit = () => { const t = input; if (!t.trim() || busy) return; setInput(''); void send(t) }
  const retry = () => {
    if (conversationId) void send('', true)
    else { const last = [...messages].reverse().find(m => m.role === 'user'); if (last) { setMessages(old => old.filter(m => m !== last)); void send(last.content) } }
  }
  const clear = async () => {
    setConfirmClear(false)
    if (conversationId) { try { await api.chatClear(conversationId) } catch { /* ignore */ } }
    setMessages([]); setConversationId(null); setError(null)
    inputRef.current?.focus()
  }
  const starters = STARTERS[article.category] ?? DEFAULT_STARTERS
  const scrollToSource = (id: string) => document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })

  return (
    <section className="cmp" aria-label="Ask The Daily Archive">
      <button type="button" className="cmp-head" onClick={() => setOpen(o => !o)} aria-expanded={open}>
        <span className="cmp-icon"><MessageCircle size={18} /></span>
        <span className="cmp-title"><b>ASK THE DAILY ARCHIVE</b><small>AI NEWS COMPANION · {article.category.toUpperCase()} DESK FIRST · SEARCHES THE WHOLE PAPER</small></span>
        <span className="cmp-toggle">{open ? <>COLLAPSE <ChevronUp size={13} /></> : <>EXPAND <ChevronDown size={13} /></>}</span>
      </button>
      {open && (
        <div className="cmp-body">
          <div className="cmp-thread" role="log" aria-live="polite" aria-label="Conversation">
            {loaded && messages.length === 0 && !busy && (
              <div className="cmp-empty">
                <p>Ask about this story, its history, the people and clubs or companies involved, or how it connects to other news in your paper.</p>
                <div className="cmp-starters">{starters.map(s => <button key={s} type="button" onClick={() => void send(s)}>{s}</button>)}</div>
              </div>
            )}
            {messages.map((m, i) => (
              <article key={m.id || i} className={`cmp-msg ${m.role}`}>
                <div className="cmp-label">{m.role === 'user' ? 'YOU' : 'THE ARCHIVE'}</div>
                {m.role === 'user' ? <p className="cmp-user-text">{m.content}</p> : renderMarkdown(m.content, n => scrollToSource(`msg${m.id}-source-${n}`))}
                {m.role === 'assistant' && m.meta?.evidence_status && EVIDENCE_NOTE[m.meta.evidence_status] && <p className="cmp-note">⚠ {EVIDENCE_NOTE[m.meta.evidence_status]}</p>}
                {m.role === 'assistant' && !!m.meta?.grounding_removed && <p className="cmp-note">Some statements were removed because the sources did not support them.</p>}
                {m.role === 'assistant' && m.sources && m.sources.length > 0 && <Sources sources={m.sources} prefix={`msg${m.id}-source`} onOpenArticle={onOpenArticle} />}
              </article>
            ))}
            {busy && <p className="cmp-thinking" role="status"><RefreshCw className="spin" size={14} /> Searching your newspaper and preparing an answer…</p>}
            {error && (
              <div className="cmp-error" role="alert">
                <span>{error.message}</span>
                {error.canRetry && <button type="button" onClick={retry} disabled={busy}><RotateCcw size={12} /> RETRY</button>}
              </div>
            )}
            <div ref={endRef} />
          </div>
          <form className="cmp-composer" onSubmit={e => { e.preventDefault(); submit() }}>
            <textarea ref={inputRef} value={input} rows={2} maxLength={4000} aria-label="Your question"
              placeholder={`Ask anything about ${article.category}, this story, or a related one…`}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit() } }} />
            <button type="submit" disabled={busy || !input.trim()}><Send size={14} /> ASK</button>
          </form>
          <div className="cmp-foot">
            <span>Enter to send · Shift+Enter for a new line · Answers cite only the stories retrieved</span>
            {(messages.length > 0 || conversationId) && (confirmClear
              ? <span className="cmp-confirm">Clear this conversation? <button type="button" onClick={clear}>YES, CLEAR</button><button type="button" onClick={() => setConfirmClear(false)}>CANCEL</button></span>
              : <button type="button" className="cmp-clear" onClick={() => setConfirmClear(true)}><Trash2 size={12} /> CLEAR CONVERSATION</button>)}
          </div>
        </div>
      )}
    </section>
  )
}

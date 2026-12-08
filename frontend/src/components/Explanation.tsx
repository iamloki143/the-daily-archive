import { useState } from 'react'
import { RefreshCw, Sparkles } from 'lucide-react'
import { api, ApiError } from '../api'
import { renderMarkdown } from '../markdown'
import type { Article, ExplanationResult, ExplanationSource } from '../types'

type Props = { article: Article; onOpenArticle?: (id: number) => void }

export default function Explanation({ article, onOpenArticle }: Props) {
  const initial: ExplanationResult | null = article.detailed_summary
    ? { summary: article.detailed_summary, basis: article.detailed_summary_basis, sources: article.detailed_summary_sources ?? [], provider: 'saved' }
    : null
  const [data, setData] = useState<ExplanationResult | null>(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const run = async (regenerate: boolean) => {
    setBusy(true); setError('')
    try { setData(await api.explain(article.id, regenerate)) }
    catch (e) { setError(e instanceof ApiError ? e.message : 'Could not prepare the AI explanation.') }
    finally { setBusy(false) }
  }
  const link = (s: ExplanationSource) =>
    s.kind === 'archive' && s.id && onOpenArticle
      ? <a href={`/?article=${s.id}`} onClick={e => { e.preventDefault(); onOpenArticle(s.id as number) }}>{s.title}</a>
      : <a href={s.url} target="_blank" rel="noreferrer">{s.title} ↗</a>

  return (
    <section className="explain" aria-label="AI explanation">
      <div className="explain-head">
        <span><Sparkles size={13} /> AI EXPLANATION · SOURCE-GROUNDED</span>
        {data && <button type="button" className="ghost-btn" onClick={() => run(true)} disabled={busy}><RefreshCw size={12} className={busy ? 'spin' : ''} /> REGENERATE</button>}
      </div>
      {busy && <p className="detail-status" role="status">Reading the publisher material and preparing an explanation…</p>}
      {!busy && error && <p className="detail-error" role="alert">{error} <span>You can still read the publisher&apos;s report from the link below.</span></p>}
      {!busy && !data && !error && (
        <div className="explain-empty">
          <p>Get a plain-language explanation built only from the publisher&apos;s own material — no outside facts, numbers or quotes are added.</p>
          <button type="button" className="solid-btn" onClick={() => run(false)}>EXPLAIN THIS STORY</button>
        </div>
      )}
      {!busy && data && (
        <>
          {renderMarkdown(data.summary, n => document.getElementById(`explain-source-${n}`)?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }))}
          {data.sources.length > 0 && (
            <div className="explain-sources"><b>SOURCES</b>
              <ol>{data.sources.map((s, i) => <li key={i} id={`explain-source-${i + 1}`}><span>{s.label}</span>{link(s)}<small>{s.publisher}</small></li>)}</ol>
            </div>
          )}
          <div className="basis-note">SOURCE MATERIAL: {(data.basis || 'not recorded').toUpperCase()}</div>
          {!!data.grounding_removed && <p className="explain-note">{data.grounding_removed} unsupported statement(s) were removed from this explanation.</p>}
        </>
      )}
      <p className="detail-disclaimer">An AI-written explanation, not the publisher&apos;s article. It is limited to the material retrieved; the publisher&apos;s report has the complete and latest coverage.</p>
    </section>
  )
}

import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Bookmark, BookmarkCheck, ExternalLink } from 'lucide-react'
import { api } from '../api'
import { cleanExcerpt, formatDate, hasRealExcerpt } from '../format'
import type { Article } from '../types'
import ArticleImage from './ArticleImage'
import Companion from './Companion'
import Explanation from './Explanation'

type Props = { id: number; onBack: () => void; onOpen: (id: number) => void; onBookmarkChange?: (id: number, saved: boolean) => void }

export default function ArticlePage({ id, onBack, onOpen, onBookmarkChange }: Props) {
  const [article, setArticle] = useState<Article | null>(null)
  const [missing, setMissing] = useState(false)
  const [related, setRelated] = useState<Article[]>([])
  const [tab, setTab] = useState<'source' | 'ai'>('source')
  const counted = useRef<number | null>(null)

  useEffect(() => {
    let live = true
    setArticle(null); setMissing(false); setRelated([]); setTab('source')
    const track = counted.current !== id          // count one view per visit (StrictMode mounts twice in dev)
    counted.current = id
    api.article(id, track).then(a => live && setArticle(a)).catch(() => live && setMissing(true))
    api.related(id).then(r => live && setRelated(r)).catch(() => undefined)
    window.scrollTo?.({ top: 0 })
    return () => { live = false }
  }, [id])

  if (missing) return <div className="empty"><h3>Story not found.</h3><p>It may have been removed from your archive.</p><button className="solid-btn" onClick={onBack}>BACK TO THE PAPER</button></div>
  if (!article) return <div className="loading">Opening the page…</div>

  const toggle = async () => {
    const d = await api.toggleBookmark(article.id)
    setArticle({ ...article, bookmarked: d.bookmarked }); onBookmarkChange?.(article.id, d.bookmarked)
  }
  return (
    <article className="ap" data-testid="article-page">
      <button type="button" className="ap-back" onClick={onBack}><ArrowLeft size={14} /> BACK TO THE PAPER</button>
      <header className="ap-head">
        <div className="edition-kicker">THE DAILY ARCHIVE <span>—</span> {article.category.toUpperCase()} DESK</div>
        <h1>{article.headline}</h1>
        {article.subheading && <h2>{article.subheading}</h2>}
        <div className="ap-byline">
          <span>BY {article.source_name.toUpperCase()}</span><time dateTime={article.published_at}>{formatDate(article.published_at)}</time>
          {article.source_url && <a href={article.source_url} target="_blank" rel="noreferrer">ORIGINAL REPORT <ExternalLink size={11} /></a>}
          <button type="button" className="bookmark-btn" onClick={toggle} aria-label={article.bookmarked ? 'Remove bookmark' : 'Bookmark this story'}>{article.bookmarked ? <BookmarkCheck size={18} /> : <Bookmark size={18} />}</button>
        </div>
      </header>
      <div className="ap-grid">
        <div className="ap-main">
          <ArticleImage article={article} ratio="16/9" caption eager />
          <div className="ap-tabs" role="tablist">
            <button role="tab" aria-selected={tab === 'source'} className={tab === 'source' ? 'on' : ''} onClick={() => setTab('source')}>PUBLISHER EXCERPT</button>
            <button role="tab" aria-selected={tab === 'ai'} className={tab === 'ai' ? 'on ai' : 'ai'} onClick={() => setTab('ai')}>AI EXPLANATION</button>
          </div>
          {tab === 'source'
            ? <section className="ap-excerpt">
                <p className="article-excerpt">{hasRealExcerpt(article.content) ? cleanExcerpt(article.content) : 'The publisher supplied a headline but no readable excerpt. Open the original report for its coverage.'}</p>
                <p className="source-excerpt-note">PUBLISHER-PROVIDED FEED EXCERPT</p>
                {article.source_url && <a className="continue-reading-link" href={article.source_url} target="_blank" rel="noreferrer">Continue reading at {article.source_name} ↗</a>}
              </section>
            : <Explanation article={article} onOpenArticle={onOpen} />}
        </div>
        <aside className="ap-side" aria-label="Related stories">
          <div className="side-head">RELATED STORIES</div>
          {related.length === 0 && <p className="muted-note">No closely related stories in your archive yet.</p>}
          {related.map(r => (
            <a key={r.id} className="rel" href={`/?article=${r.id}`} onClick={e => { e.preventDefault(); onOpen(r.id) }}>
              <ArticleImage article={r} ratio="3/2" />
              <span><small>{r.category.toUpperCase()} · {r.source_name}</small><b>{r.headline}</b></span>
            </a>
          ))}
        </aside>
      </div>
      <Companion article={article} onOpenArticle={onOpen} />
      <div className="article-bottom"><span>ISSUE NO. {String(article.id).padStart(3, '0')}</span><span>{article.event_date ? `EVENT: ${article.event_date}` : 'A PERSONAL EDITION'}</span></div>
    </article>
  )
}

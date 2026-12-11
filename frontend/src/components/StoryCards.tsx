import { Bookmark, BookmarkCheck } from 'lucide-react'
import { cleanExcerpt, formatDate, hasRealExcerpt, shortDate } from '../format'
import type { Article } from '../types'
import ArticleImage from './ArticleImage'

type CardProps = { article: Article; onOpen: (id: number) => void; onBookmark: (id: number) => void }

function Open({ article, onOpen, children, className }: { article: Article; onOpen: (id: number) => void; children: React.ReactNode; className?: string }) {
  return <a className={className} href={`/?article=${article.id}`} onClick={e => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); onOpen(article.id) }}>{children}</a>
}

const APPROX_DATE = new Set(['provider_seen', 'ingested'])

function Meta({ article }: { article: Article }) {
  const approx = !!article.date_basis && APPROX_DATE.has(article.date_basis)
  return (
    <div className="story-meta">
      <span className="category-tag">{article.category.toUpperCase()}</span>
      <span>{article.source_name}</span>
      {article.country_code && <span className="geo-tag" title="Country of the publisher, as stated by its source">{article.country_code}</span>}
      {article.language_code && <span className="geo-tag" title="Language of the report">{article.language_code.toUpperCase()}</span>}
      <time dateTime={article.published_at} title={approx ? 'The publisher gave no publication time; this is when the news index first saw it or when it was collected.' : undefined}>
        {approx ? 'first seen ' : ''}{shortDate(article.published_at)}
      </time>
    </div>
  )
}

/** Why this story is in For You. Every line comes from a score component that really applied. */
function Reasons({ article }: { article: Article }) {
  const reasons = article.recommendation_reasons
  if (!reasons?.length) return null
  return <ul className="reasons" aria-label="Why you are seeing this story">{reasons.slice(0, 2).map(r => <li key={r}>{r}</li>)}</ul>
}

const BookmarkBtn = ({ article, onBookmark }: { article: Article; onBookmark: (id: number) => void }) => (
  <button type="button" className="bookmark-btn" onClick={() => onBookmark(article.id)} aria-label={article.bookmarked ? 'Remove bookmark' : 'Bookmark this story'} aria-pressed={article.bookmarked}>
    {article.bookmarked ? <BookmarkCheck size={18} /> : <Bookmark size={18} />}
  </button>
)

export function LeadStory({ article, onOpen, onBookmark }: CardProps) {
  return (
    <article className="story lead" data-testid="lead-story">
      <div className="lead-copy">
        <Meta article={article} />
        <Open article={article} onOpen={onOpen}><h2>{article.headline}</h2></Open>
        {article.subheading && <h3>{article.subheading}</h3>}
        {hasRealExcerpt(article.content) && <p className="story-excerpt">{cleanExcerpt(article.content)}</p>}
        <Reasons article={article} />
        <div className="story-foot"><Open article={article} onOpen={onOpen} className="story-more">READ &amp; ASK →</Open><BookmarkBtn article={article} onBookmark={onBookmark} /></div>
      </div>
      <Open article={article} onOpen={onOpen} className="lead-pic"><ArticleImage article={article} ratio="3/2" eager /></Open>
    </article>
  )
}

export function SecondaryStory({ article, onOpen, onBookmark }: CardProps) {
  return (
    <article className="story secondary">
      <Open article={article} onOpen={onOpen}><ArticleImage article={article} ratio="3/2" /></Open>
      <Meta article={article} />
      <Open article={article} onOpen={onOpen}><h2>{article.headline}</h2></Open>
      {hasRealExcerpt(article.content) && <p className="story-excerpt">{cleanExcerpt(article.content)}</p>}
      <Reasons article={article} />
      <div className="story-foot"><Open article={article} onOpen={onOpen} className="story-more">READ →</Open><BookmarkBtn article={article} onBookmark={onBookmark} /></div>
    </article>
  )
}

export function BriefStory({ article, onOpen, onBookmark }: CardProps) {
  return (
    <article className="story brief">
      <div className="brief-copy">
        <Meta article={article} />
        <Open article={article} onOpen={onOpen}><h2>{article.headline}</h2></Open>
        <Reasons article={article} />
        <div className="story-foot"><span className="story-when">{formatDate(article.published_at)}</span><BookmarkBtn article={article} onBookmark={onBookmark} /></div>
      </div>
      <Open article={article} onOpen={onOpen} className="brief-pic"><ArticleImage article={article} ratio="3/2" /></Open>
    </article>
  )
}

/** Editorial front page: a lead, a second tier of larger stories, then desk-by-desk briefs. */
export function FrontPage({ articles, onOpen, onBookmark, grouped = true }: { articles: Article[]; onOpen: (id: number) => void; onBookmark: (id: number) => void; grouped?: boolean }) {
  if (!articles.length) return null
  const [lead, ...rest] = articles
  const second = rest.slice(0, 4)
  const others = rest.slice(4)
  const desks = grouped ? [...new Set(others.map(a => a.category))] : []
  return (
    <div className="front">
      <LeadStory article={lead} onOpen={onOpen} onBookmark={onBookmark} />
      {second.length > 0 && <div className="second-tier">{second.map(a => <SecondaryStory key={a.id} article={a} onOpen={onOpen} onBookmark={onBookmark} />)}</div>}
      {grouped
        ? desks.map(desk => (
            <section key={desk} className="desk">
              <div className="section-rule"><span>{desk.toUpperCase()} DESK</span><span>{others.filter(a => a.category === desk).length} STORIES</span></div>
              <div className="brief-grid">{others.filter(a => a.category === desk).map(a => <BriefStory key={a.id} article={a} onOpen={onOpen} onBookmark={onBookmark} />)}</div>
            </section>))
        : <div className="brief-grid">{others.map(a => <BriefStory key={a.id} article={a} onOpen={onOpen} onBookmark={onBookmark} />)}</div>}
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, ExternalLink, Layers, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { formatDate, shortDate } from '../format'
import type { EventDetail, EventSummary } from '../types'

type Props = { eventId: number | null; onSelect: (id: number | null) => void; onOpenArticle: (id: number) => void }

const TIME_BASIS: Record<string, string> = { provider_seen: 'first seen', ingested: 'collected', updated: 'updated' }

export function EventTimeline({ eventId, onBack, onOpenArticle }: { eventId: number; onBack?: () => void; onOpenArticle: (id: number) => void }) {
  const [event, setEvent] = useState<EventDetail | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    setEvent(null); setError('')
    api.event(eventId).then(e => live && setEvent(e)).catch(e => live && setError(e instanceof Error ? e.message : 'Could not load this story.'))
    return () => { live = false }
  }, [eventId])
  if (error) return <div className="empty" role="alert"><h3>This developing story could not be opened.</h3><p>{error}</p>{onBack && <button className="solid-btn" onClick={onBack}>BACK</button>}</div>
  if (!event) return <div className="loading"><RefreshCw className="spin" /> Opening the file…</div>
  return (
    <section className="event-detail" data-testid="event-detail">
      {onBack && <button type="button" className="ap-back" onClick={onBack}><ArrowLeft size={14} /> ALL DEVELOPING STORIES</button>}
      <div className="edition-kicker">{event.category.toUpperCase()} <span>—</span> {event.article_count} REPORTS FROM {event.publisher_count} PUBLISHERS</div>
      <h1 className="event-title">{event.title}</h1>
      <p className="event-span">First reported {formatDate(event.first_reported_at)} · Latest report {formatDate(event.latest_update_at)}</p>
      <div className="geo-row">
        {event.reporting_countries.length > 0 && <span><b>Reported from:</b> {event.reporting_countries.join(', ')}</span>}
        {event.mentioned_countries.length > 0 && <span><b>Countries named in headlines:</b> {event.mentioned_countries.join(', ')}</span>}
        {event.languages.length > 0 && <span><b>Languages:</b> {event.languages.join(', ').toUpperCase()}</span>}
      </div>
      <ol className="timeline" aria-label="Timeline of reports">
        {event.timeline.map(t => (
          <li key={t.article_id} className={`tl-item tl-${t.type}`}>
            <div className="tl-when"><time dateTime={t.published_at}>{formatDate(t.published_at)}</time>
              {TIME_BASIS[t.time_basis] && <small title={t.time_note}>{TIME_BASIS[t.time_basis]}</small>}</div>
            <div className="tl-body">
              <div className="tl-who"><b>{t.publisher}</b>{t.country_code && <span className="geo-tag">{t.country_code}</span>}
                {t.language_code && <span className="geo-tag">{t.language_code.toUpperCase()}</span>}
                <span className={`type-badge type-${t.type}`}>{t.type_label}</span></div>
              <a className="tl-head" href={`/?article=${t.article_id}`} onClick={e => { e.preventDefault(); onOpenArticle(t.article_id) }}>{t.headline}</a>
              <div className="tl-links">
                <a href={t.source_url} target="_blank" rel="noreferrer">ORIGINAL REPORT <ExternalLink size={10} /></a>
                {t.latest_update_at && <small>Publisher updated {formatDate(t.latest_update_at)}</small>}
                {t.via && <small>via {t.via}</small>}
              </div>
            </div>
          </li>
        ))}
      </ol>
      <p className="coverage-note">{event.label_note}</p>
      <p className="coverage-note">{event.method_note}</p>
    </section>
  )
}

export default function DevelopingStories({ eventId, onSelect, onOpenArticle }: Props) {
  const [items, setItems] = useState<EventSummary[]>([])
  const [total, setTotal] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async (offset: number) => {
    setLoading(true); setError('')
    try {
      const r = await api.events(offset)
      setItems(old => (offset === 0 ? r.items : [...old, ...r.items])); setTotal(r.total); setHasMore(r.has_more)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load developing stories.') }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void load(0) }, [load])

  if (eventId !== null) return <EventTimeline eventId={eventId} onBack={() => onSelect(null)} onOpenArticle={onOpenArticle} />
  return (
    <div data-testid="developing-stories">
      <section className="page-heading">
        <div className="eyebrow"><Layers size={13} /> DEVELOPING STORIES</div>
        <h1>One event, <em>many reports.</em></h1>
        <p>When several publishers cover the same event, their reports are gathered here in the order they appeared. Titles are the publishers' own headlines.</p>
      </section>
      <div className="section-rule"><span>MOST RECENTLY UPDATED</span><span>{total} STORIES</span></div>
      {error && <div className="empty" role="alert"><h3>Developing stories could not be loaded.</h3><p>{error}</p><button className="solid-btn" onClick={() => void load(0)}>TRY AGAIN</button></div>}
      {!error && loading && items.length === 0 && <div className="loading"><RefreshCw className="spin" /> Collecting the file…</div>}
      {!error && !loading && items.length === 0 && <div className="empty"><Layers size={30} /><h3>No developing stories yet.</h3><p>A story appears here once at least two different publishers have reported the same event. Run a sync, or check back after the next automatic update.</p></div>}
      <div className="event-list">
        {items.map(ev => (
          <button key={ev.id} className="event-card" onClick={() => onSelect(ev.id)}>
            <span className="category-tag">{ev.category.toUpperCase()}</span>
            <h2>{ev.title}</h2>
            <span className="event-facts">{ev.article_count} reports · {ev.publisher_count} publishers{ev.reporting_countries.length ? ` · ${ev.reporting_countries.join(', ')}` : ''}</span>
            <span className="event-facts">First reported {shortDate(ev.first_reported_at)} · updated {formatDate(ev.latest_update_at)}</span>
          </button>
        ))}
      </div>
      {hasMore && <div className="load-more"><button className="ghost-btn" disabled={loading} onClick={() => void load(items.length)}>LOAD MORE</button></div>}
    </div>
  )
}

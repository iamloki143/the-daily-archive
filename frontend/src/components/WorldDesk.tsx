import { useCallback, useEffect, useRef, useState } from 'react'
import { Globe2, RefreshCw } from 'lucide-react'
import { api } from '../api'
import type { Article, LanguageInfo, RegionInfo } from '../types'
import { BriefStory } from './StoryCards'

const DESKS = ['World Politics', 'Indian Politics', 'Business', 'Technology', 'Sports', 'Football', 'Science', 'Earth & Discovery', 'Stock Market', 'Entertainment']
const FALLBACK_REGIONS = ['Worldwide', 'Asia', 'Europe', 'North America', 'South America', 'Africa', 'Middle East', 'Oceania', 'India']

type Props = { onOpen: (id: number) => void }

export default function WorldDesk({ onOpen }: Props) {
  const [regions, setRegions] = useState<RegionInfo[]>([])
  const [languages, setLanguages] = useState<LanguageInfo[]>([])
  const [region, setRegion] = useState('Worldwide')
  const [language, setLanguage] = useState('')
  const [category, setCategory] = useState('')
  const [items, setItems] = useState<Article[]>([])
  const [total, setTotal] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [note, setNote] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const ticket = useRef(0)

  useEffect(() => {
    api.regions().then(r => setRegions(r.regions)).catch(() => undefined)
    api.languages().then(l => setLanguages(l.languages)).catch(() => undefined)
  }, [])

  const fetchPage = useCallback(async (offset: number) => {
    const mine = ++ticket.current           // ignore answers that arrive after a newer filter choice
    setLoading(true); setError('')
    try {
      const r = await api.globalNews({ region, language, category, offset, limit: 24 })
      if (mine !== ticket.current) return
      setItems(old => (offset === 0 ? r.items : [...old, ...r.items]))
      setTotal(r.total); setHasMore(r.has_more); setNote(r.coverage?.note ?? '')
    } catch (e) {
      if (mine === ticket.current) setError(e instanceof Error ? e.message : 'Could not load world news.')
    } finally {
      if (mine === ticket.current) setLoading(false)
    }
  }, [region, language, category])

  useEffect(() => { void fetchPage(0) }, [fetchPage])

  const toggleBookmark = async (id: number) => {
    try {
      const d = await api.toggleBookmark(id)
      setItems(old => old.map(a => (a.id === id ? { ...a, bookmarked: d.bookmarked } : a)))
    } catch { /* leave the card as it was */ }
  }
  const counts = new Map(regions.map(r => [r.name, r.article_count]))
  const regionNames = regions.length ? regions.map(r => r.name) : FALLBACK_REGIONS

  return (
    <div data-testid="world-desk">
      <section className="page-heading">
        <div className="eyebrow"><Globe2 size={13} /> THE WORLD DESK</div>
        <h1>The world, <em>as reported.</em></h1>
        <p>Stories from publishers and news indexes around the globe, in their original languages, with the source always one click away.</p>
      </section>
      <div className="world-filters" role="group" aria-label="Region">
        {regionNames.map(r => (
          <button key={r} className={r === region ? 'chip active' : 'chip'} aria-pressed={r === region} onClick={() => setRegion(r)}>
            {r}{counts.has(r) ? <small> {counts.get(r)}</small> : null}
          </button>
        ))}
      </div>
      <div className="world-selects">
        <label>Language
          <select value={language} onChange={e => setLanguage(e.target.value)} aria-label="Language">
            <option value="">All languages</option>
            {languages.map(l => <option key={l.code} value={l.code}>{l.name} ({l.article_count})</option>)}
          </select>
        </label>
        <label>Desk
          <select value={category} onChange={e => setCategory(e.target.value)} aria-label="Desk">
            <option value="">All desks</option>
            {DESKS.map(d => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
      </div>
      <div className="section-rule"><span>{region.toUpperCase()}{language ? ` · ${language.toUpperCase()}` : ''}</span><span>{total} STORIES</span></div>
      {error && <div className="empty" role="alert"><h3>The world desk could not be loaded.</h3><p>{error}</p><button className="solid-btn" onClick={() => void fetchPage(0)}>TRY AGAIN</button></div>}
      {!error && loading && items.length === 0 && <div className="loading"><RefreshCw className="spin" /> Gathering dispatches…</div>}
      {!error && !loading && items.length === 0 && (
        <div className="empty"><Globe2 size={30} /><h3>Nothing here yet.</h3>
          <p>No stories match these filters. Stories whose source did not state a country or language are not guessed into a region, so a filtered view can be smaller than the full archive.</p></div>
      )}
      {items.length > 0 && <div className="brief-grid">{items.map(a => <BriefStory key={a.id} article={a} onOpen={onOpen} onBookmark={toggleBookmark} />)}</div>}
      {hasMore && !error && <div className="load-more"><button className="ghost-btn" disabled={loading} onClick={() => void fetchPage(items.length)}>{loading ? 'LOADING…' : 'LOAD MORE STORIES'}</button></div>}
      {note && <p className="coverage-note">{note}</p>}
    </div>
  )
}

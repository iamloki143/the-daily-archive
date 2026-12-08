import { useCallback, useEffect, useState } from 'react'
import { Bookmark, Compass, Library, Menu, Newspaper, Radio, RefreshCw, Search, SlidersHorizontal, X } from 'lucide-react'
import { api } from './api'
import ArticlePage from './components/ArticlePage'
import { FrontPage } from './components/StoryCards'
import type { Article, Category, Page, Topic } from './types'

const QUICK_TOPICS: Array<[string, string]> = [
  ['Manchester United', 'Team'], ['Real Madrid', 'Team'], ['Champions League', 'Competition'], ['La Liga', 'Competition'],
  ['OpenAI', 'Company'], ['Anthropic', 'Company'], ['Hollywood', 'Entertainment'],
]

function readArticleId(): number | null {
  const n = Number(new URLSearchParams(window.location.search).get('article'))
  return Number.isInteger(n) && n > 0 ? n : null
}

function App() {
  const [page, setPage] = useState<Page>('home')
  const [articleId, setArticleId] = useState<number | null>(readArticleId())
  const [articles, setArticles] = useState<Article[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [topics, setTopics] = useState<Topic[]>([])
  const [topicName, setTopicName] = useState('')
  const [topicType, setTopicType] = useState('Team')
  const [topicError, setTopicError] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [mobileMenu, setMobileMenu] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [syncMessage, setSyncMessage] = useState('')

  const load = useCallback(async (all = false) => {
    setLoading(true); setLoadError('')
    try {
      const [a, c, t] = await Promise.all([api.news(all ? '' : '?followed_only=true'), api.categories(), api.topics()])
      setArticles(a); setCategories(c); setTopics(t)
    } catch (e) { setLoadError(e instanceof Error ? e.message : 'Could not load the paper.') }
    finally { setLoading(false) }
  }, [])

  // Browser back/forward and deep links (?article=ID, also used by source links)
  useEffect(() => {
    const onPop = () => setArticleId(readArticleId())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  useEffect(() => { void load(false) }, [load])

  const openArticle = useCallback((id: number) => {
    window.history.pushState({}, '', `/?article=${id}`)
    setArticleId(id); setMobileMenu(false)
  }, [])
  const closeArticle = useCallback(() => {
    window.history.pushState({}, '', '/')
    setArticleId(null)
  }, [])

  const changePage = async (p: Page) => {
    if (articleId) closeArticle()
    setPage(p); setMobileMenu(false)
    if (p === 'bookmarks') { setLoading(true); try { setArticles(await api.bookmarks()) } finally { setLoading(false) } }
    else if (p === 'recommended') { setLoading(true); try { setArticles(await api.recommendations()) } catch (e) { setLoadError(e instanceof Error ? e.message : 'Could not load recommendations.') } finally { setLoading(false) } }
    else if (p === 'home' || p === 'discover') void load(p === 'discover')
  }
  const runSearch = async (q = query) => {
    if (!q.trim()) return
    setLoading(true)
    try { setArticles(await api.search(q)) } finally { setLoading(false) }
  }
  const openSearch = (q: string, fetcher: () => Promise<Article[]>) => {
    if (articleId) closeArticle()
    setPage('search'); setQuery(q); setLoading(true); setMobileMenu(false)
    fetcher().then(setArticles).finally(() => setLoading(false))
  }
  const toggleBookmark = async (id: number) => {
    const d = await api.toggleBookmark(id)
    setArticles(old => (page === 'bookmarks' && !d.bookmarked ? old.filter(a => a.id !== id) : old.map(a => (a.id === id ? { ...a, bookmarked: d.bookmarked } : a))))
  }
  const toggleFollow = async (name: string) => { await api.toggleCategory(name); setCategories(await api.categories()); if (page === 'home') void load(false) }
  const addTopic = async (name = topicName, type = topicType) => {
    if (!name.trim()) return
    setTopicError('')
    try { const t = await api.addTopic(name.trim(), type); setTopics(old => [...old, t].sort((a, b) => a.name.localeCompare(b.name))); setTopicName(''); if (page === 'home') void load(false) }
    catch (e) { setTopicError(e instanceof Error ? e.message : 'Could not follow this topic.') }
  }
  const removeTopic = async (id: number) => { await api.removeTopic(id); setTopics(old => old.filter(t => t.id !== id)); if (page === 'home') void load(false) }
  const syncNews = async () => {
    setSyncing(true); setSyncMessage('Checking publisher feeds…')
    try {
      const d = await api.sync(); setSyncMessage(d.message || 'Feed check finished.')
      if (page === 'search') await runSearch(); else if (page === 'bookmarks') setArticles(await api.bookmarks()); else if (page === 'recommended') setArticles(await api.recommendations()); else await load(page === 'discover')
    } catch { setSyncMessage('Could not reach the news service. Check that the backend is running.') }
    finally { setSyncing(false) }
  }

  const nav = [
    { id: 'home' as Page, label: 'Your Paper', icon: Newspaper }, { id: 'recommended' as Page, label: 'For You', icon: SlidersHorizontal }, { id: 'discover' as Page, label: 'All News', icon: Compass },
    { id: 'search' as Page, label: 'Search', icon: Search }, { id: 'bookmarks' as Page, label: 'Bookmarks', icon: Library },
  ]
  const inArticle = articleId !== null

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileMenu ? 'open' : ''}`}>
        <div className="brand"><div className="brand-mark">DA</div><div><b>THE DAILY ARCHIVE</b><small>YOUR WORLD. YOUR PAPER.</small></div><button className="close-menu" onClick={() => setMobileMenu(false)} aria-label="Close menu"><X /></button></div>
        <div className="side-label">YOUR NEWSPAPER</div>
        <nav>{nav.map(n => <button key={n.id} className={!inArticle && page === n.id ? 'nav-item selected' : 'nav-item'} onClick={() => changePage(n.id)}><n.icon size={18} />{n.label}</button>)}</nav>
        <div className="side-divider" />
        <div className="category-heading"><span className="side-label">FOLLOWING</span><SlidersHorizontal size={14} /></div>
        <div className="category-list">
          {categories.filter(c => c.followed).map(c => <button key={c.name} onClick={() => openSearch(c.name, () => api.news(`?category=${encodeURIComponent(c.name)}`))}><i /> {c.name}</button>)}
          {topics.map(t => <button key={t.id} onClick={() => openSearch(t.name, () => api.news(`?topic=${encodeURIComponent(t.name)}`))}><i /> {t.name}</button>)}
          {!categories.some(c => c.followed) && topics.length === 0 && <small className="muted">Follow topics to build your paper.</small>}
        </div>
        <div className="sidebar-bottom"><div className="edition"><span className="live-dot" /> PERSONAL EDITION <b>VOL. 001</b></div><small>Made for curious minds.</small></div>
      </aside>
      {mobileMenu && <div className="scrim" onClick={() => setMobileMenu(false)} />}
      <main className="main-area">
        <header className="topbar">
          <button className="mobile-menu" onClick={() => setMobileMenu(true)} aria-label="Open menu"><Menu /></button>
          <div className="breadcrumb">THE DAILY ARCHIVE <span>/</span> {inArticle ? 'ARTICLE' : page.toUpperCase()}</div>
          <div className="top-actions">
            <span className="date-today">YOUR PERSONAL EDITION</span>
            <button className="sync-button" onClick={syncNews} disabled={syncing} title="Fetch latest stories from RSS sources"><RefreshCw size={14} className={syncing ? 'spin' : ''} /><span>{syncing ? 'SYNCING' : 'SYNC NEWS'}</span></button>
            <button className="icon-button" onClick={() => changePage('bookmarks')} aria-label="Bookmarks"><Bookmark size={18} /></button>
            <div className="avatar">L</div>
          </div>
        </header>
        <div className="content-wrap">
          {syncMessage && <div className="sync-message">{syncMessage}</div>}
          {inArticle ? <ArticlePage id={articleId} onBack={closeArticle} onOpen={openArticle} /> : <>
            {page === 'home' && <>
              <section className="page-intro"><div><div className="eyebrow">LIVE EDITION <span>•</span> VOL. 001</div><h1>Your world,<br /><em>in the headlines.</em></h1><p>A newspaper shaped around the things you care about.</p></div><div className="intro-stamp"><span>THE</span><b>DAILY<br />ARCHIVE</b><small>EST. 2026</small></div></section>
              <section className="follow-strip"><div><span className="eyebrow">YOUR INTERESTS</span><b>Choose what makes the front page</b></div><div className="follow-chips">{categories.map(c => <button key={c.name} className={c.followed ? 'chip active' : 'chip'} onClick={() => toggleFollow(c.name)}>{c.followed ? '✓' : '＋'} {c.name}</button>)}</div></section>
              <section className="topic-manager">
                <div className="topic-manager-head"><div><span className="eyebrow">PERSONALIZE YOUR FRONT PAGE</span><h2>Follow the stories <em>you care about.</em></h2><p>Teams, leagues, AI companies, studios, films, people and more.</p></div><span className="topic-count">{topics.length} TOPICS FOLLOWED</span></div>
                <form className="topic-add" onSubmit={e => { e.preventDefault(); void addTopic() }}>
                  <input value={topicName} onChange={e => setTopicName(e.target.value)} maxLength={120} placeholder="e.g. Manchester United, OpenAI, Hollywood" aria-label="Topic to follow" />
                  <select value={topicType} onChange={e => setTopicType(e.target.value)} aria-label="Topic type">{['Team', 'Competition', 'Company', 'Technology', 'Entertainment', 'Person', 'Other'].map(t => <option key={t}>{t}</option>)}</select>
                  <button type="submit">+ FOLLOW</button>
                </form>
                {topicError && <p className="topic-error">{topicError}</p>}
                <div className="topic-suggestions"><span>QUICK ADD</span>{QUICK_TOPICS.filter(([n]) => !topics.some(t => t.name.toLowerCase() === n.toLowerCase())).map(([n, t]) => <button key={n} onClick={() => void addTopic(n, t)}>+ {n}</button>)}</div>
                {topics.length > 0 && <div className="topic-following"><span>YOUR FOLLOWED TOPICS</span><div>{topics.map(t => <button key={t.id} className="topic-pill" onClick={() => openSearch(t.name, () => api.news(`?topic=${encodeURIComponent(t.name)}`))}><b>{t.name}</b><small>{t.type}</small><span role="button" aria-label={`Unfollow ${t.name}`} onClick={e => { e.stopPropagation(); void removeTopic(t.id) }}>×</span></button>)}</div></div>}
              </section>
              <div className="section-rule"><span>THE FRONT PAGE</span><span>{articles.length} STORIES SELECTED FOR YOU</span></div>
            </>}
            {page === 'recommended' && <><section className="page-heading"><div className="eyebrow"><SlidersHorizontal size={13} /> YOUR PERSONAL EDITION</div><h1>Picked for <em>you.</em></h1><p>Stories ranked from the topics you follow and the articles you read.</p></section><div className="section-rule"><span>YOUR RECOMMENDATIONS</span><span>{articles.length} STORIES</span></div></>}
            {page === 'discover' && <><section className="page-heading"><div className="eyebrow"><Radio size={13} /> THE WORLD DESK</div><h1>All <em>news.</em></h1><p>Explore every story, beyond your followed topics.</p><div className="filter-note">LIVE RSS FEED <span>•</span> AUTO-CHECKS EVERY 20 MINUTES</div></section><div className="section-rule"><span>LATEST STORIES</span><span>{articles.length} ARTICLES</span></div></>}
            {page === 'search' && <><section className="page-heading"><div className="eyebrow">THE ARCHIVE INDEX</div><h1>Find a <em>story.</em></h1><p>Search headlines, topics, people and ideas.</p>
              <div className="search-box"><Search size={19} /><input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && void runSearch()} placeholder="Try ‘artificial intelligence’ or ‘football’" aria-label="Search the archive" /><button onClick={() => void runSearch()}>SEARCH</button></div></section>
              <div className="section-rule"><span>SEARCH RESULTS</span><span>{articles.length} MATCHES</span></div></>}
            {page === 'bookmarks' && <><section className="page-heading"><div className="eyebrow">YOUR PRIVATE COLLECTION</div><h1>Saved <em>stories.</em></h1><p>Articles worth coming back to.</p></section><div className="section-rule"><span>YOUR READING LIST</span><span>{articles.length} ARTICLES</span></div></>}
            {loading ? <div className="loading"><RefreshCw className="spin" /> Gathering the latest pages…</div>
              : loadError ? <div className="empty"><h3>The paper could not be delivered.</h3><p>{loadError}</p></div>
              : articles.length === 0 ? <div className="empty"><Newspaper size={32} /><h3>No stories on this page yet.</h3><p>No live stories have been collected for this view yet. Use SYNC NEWS to check the connected publishers.</p></div>
              : <FrontPage articles={articles} onOpen={openArticle} onBookmark={toggleBookmark} grouped={page === 'home' || page === 'discover' || page === 'recommended'} />}
          </>}
          <footer className="footer"><div className="footer-brand">THE DAILY ARCHIVE</div><span>Curiosity, collected daily.</span><span>LIVE RSS EDITION · 2026</span></footer>
        </div>
      </main>
    </div>
  )
}
export default App

import { useCallback, useEffect, useState } from 'react'
import { Activity, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { formatDate } from '../format'
import type { ProviderHealth, SourceHealth, SyncRunInfo } from '../types'

const LABEL: Record<string, string> = { rss: 'Publisher RSS feeds', google_news: 'Google News RSS', gdelt: 'GDELT global index', newsdata: 'NewsData.io (optional)', topics: 'Followed-topic discovery', maintenance: 'Maintenance & indexing' }

export default function SourcesPanel() {
  const [providers, setProviders] = useState<ProviderHealth[]>([])
  const [feeds, setFeeds] = useState<SourceHealth[]>([])
  const [runs, setRuns] = useState<SyncRunInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [s, r] = await Promise.all([api.sourcesStatus(), api.syncRuns()])
      setProviders(s.provider_health); setFeeds(s.feeds); setRuns(r.runs)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load source health.') }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  const failing = feeds.filter(f => ['error', 'rate_limited', 'disabled'].includes(f.status))
  return (
    <div data-testid="sources-panel">
      <section className="page-heading">
        <div className="eyebrow"><Activity size={13} /> NEWSROOM STATUS</div>
        <h1>Where the news <em>comes from.</em></h1>
        <p>Live health of every provider. A source that is down is shown as down — it is never counted as a success.</p>
      </section>
      <div className="section-rule"><span>PROVIDERS</span><button className="ghost-btn" onClick={() => void load()}>REFRESH</button></div>
      {error && <div className="empty" role="alert"><h3>Source health is unavailable.</h3><p>{error}</p></div>}
      {loading && providers.length === 0 && !error && <div className="loading"><RefreshCw className="spin" /> Checking…</div>}
      <div className="provider-grid">
        {providers.map(p => (
          <div key={p.provider} className="provider-card">
            <div className="provider-head"><b>{LABEL[p.provider] ?? p.provider}</b><span className={`status-pill s-${!p.configured ? 'unconfigured' : !p.enabled ? 'disabled' : p.status}`}>{(!p.configured ? 'not configured' : !p.enabled ? 'disabled' : p.status).toUpperCase()}</span></div>
            <dl>
              <dt>Last success</dt><dd>{p.last_success_at ? formatDate(p.last_success_at) : '—'}</dd>
              <dt>Next run</dt><dd>{p.next_due_at ? formatDate(p.next_due_at) : '—'}</dd>
              <dt>New stories (last run)</dt><dd>{p.last_inserted}</dd>
              {p.sources.tracked > 0 && <><dt>Sources</dt><dd>{p.sources.ok} ok · {p.sources.error} failing · {p.sources.disabled} disabled</dd></>}
              {p.daily_request_limit !== undefined && <><dt>Daily requests</dt><dd>{p.daily_requests_used} / {p.daily_request_limit}</dd></>}
              {p.provider === 'newsdata' && !p.configured && <><dt>Key</dt><dd>Not configured (optional)</dd></>}
            </dl>
            {p.last_error && <p className="provider-error">{p.last_error}</p>}
          </div>
        ))}
      </div>
      {failing.length > 0 && <>
        <div className="section-rule"><span>SOURCES NEEDING ATTENTION</span><span>{failing.length}</span></div>
        <ul className="failing-list">{failing.map(f => <li key={f.key}><b>{f.label}</b> <span className={`status-pill s-${f.status}`}>{f.status.toUpperCase()}</span>{f.http_status ? ` HTTP ${f.http_status}` : ''} — {f.last_error}{f.next_retry_at ? ` (retry ${formatDate(f.next_retry_at)})` : ''}</li>)}</ul>
      </>}
      {runs.length > 0 && <>
        <div className="section-rule"><span>RECENT SYNC RUNS</span><span>{runs.length}</span></div>
        <table className="run-table"><thead><tr><th>Started</th><th>Providers</th><th>Status</th><th>Sources ok/total</th><th>New</th><th>Duplicates</th></tr></thead>
          <tbody>{runs.map(r => <tr key={r.id}><td>{formatDate(r.started_at)}</td><td>{r.providers.join(', ')}</td><td>{r.status}</td>
            <td>{r.sources.ok}/{r.sources.total}{r.sources.failed ? ` (${r.sources.failed} failed)` : ''}</td><td>{r.articles.inserted}</td><td>{r.articles.duplicate_url + r.articles.duplicate_headline}</td></tr>)}</tbody></table>
      </>}
    </div>
  )
}

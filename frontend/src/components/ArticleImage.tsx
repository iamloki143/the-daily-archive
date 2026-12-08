import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Article } from '../types'

// --- image recovery: at most two requests in flight, each article tried once per page load ---
const attempted = new Set<number>()
const waiting: Array<() => void> = []
let running = 0
function runNext() {
  while (running < 2 && waiting.length) { running++; waiting.shift()!() }
}
export function recoverImage(id: number): Promise<string> {
  if (attempted.has(id)) return Promise.resolve('')
  attempted.add(id)
  return new Promise(resolve => {
    waiting.push(() => {
      api.recoverImage(id).then(d => resolve(d.found ? d.image_url : '')).catch(() => resolve('')).finally(() => { running--; runNext() })
    })
    runNext()
  })
}
export function resetRecoveryForTests() { attempted.clear(); waiting.length = 0; running = 0 }

const TONES: Record<string, string> = {
  'World Politics': 'tone-ink', 'Indian Politics': 'tone-saffron', Technology: 'tone-slate', Football: 'tone-green',
  Science: 'tone-blue', 'Earth & Discovery': 'tone-earth', 'Stock Market': 'tone-gold', Entertainment: 'tone-plum',
}

/** Editorial placeholder: typographic, specific to THIS story (never a stock photo). */
export function Placeholder({ article }: { article: Article }) {
  const initial = (article.headline.trim().match(/[A-Za-z0-9]/)?.[0] ?? 'D').toUpperCase()
  return (
    <div className={`pic-placeholder ${TONES[article.category] ?? 'tone-ink'}`} role="img" aria-label={`No image available for: ${article.headline}`} data-testid="image-placeholder">
      <span className="pic-initial">{initial}</span>
      <span className="pic-desk">{article.category.toUpperCase()} DESK</span>
      <span className="pic-source">{article.source_name}</span>
    </div>
  )
}

type Props = { article: Article; ratio?: '16/9' | '3/2' | '1/1'; caption?: boolean; eager?: boolean }

export default function ArticleImage({ article, ratio = '3/2', caption = false, eager = false }: Props) {
  const [url, setUrl] = useState(article.image_url)
  const [failed, setFailed] = useState(false)
  useEffect(() => { setUrl(article.image_url); setFailed(false) }, [article.id, article.image_url])
  useEffect(() => {
    if (url) return
    let live = true
    recoverImage(article.id).then(found => { if (live && found) { setUrl(found); setFailed(false) } })
    return () => { live = false }
  }, [article.id, url])

  const onError = () => {
    setFailed(true)
    recoverImage(article.id).then(found => { if (found && found !== url) { setUrl(found); setFailed(false) } })
  }
  const showImg = !!url && !failed
  return (
    <figure className="pic" style={{ aspectRatio: ratio }}>
      {showImg
        ? <img src={url} alt={article.headline} loading={eager ? 'eager' : 'lazy'} decoding="async" referrerPolicy="no-referrer" onError={onError} />
        : <Placeholder article={article} />}
      {caption && showImg && <figcaption>{article.image_credit || `Image: ${article.source_name}`}</figcaption>}
    </figure>
  )
}

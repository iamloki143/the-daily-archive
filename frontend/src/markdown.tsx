import type { ReactNode } from 'react'

type Block = { type: 'p' | 'h' | 'li'; text: string }

/** Inline: **bold**, *italic*, and [n] citation markers (rendered as superscript links). */
function inline(value: string, onCite?: (n: number) => void): ReactNode[] {
  return value.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[\d+(?:\s*,\s*\d+)*\])/g).filter(Boolean).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) return <em key={i}>{part.slice(1, -1)}</em>
    const cite = part.match(/^\[(\d+(?:\s*,\s*\d+)*)\]$/)
    if (cite) {
      return (
        <sup className="cite" key={i}>
          {cite[1].split(/\s*,\s*/).map((n, j) => (
            <a key={j} href={`#source-${n}`} onClick={e => { if (onCite) { e.preventDefault(); onCite(Number(n)) } }}>{n}</a>
          ))}
        </sup>
      )
    }
    return <span key={i}>{part}</span>
  })
}

/** Small, safe Markdown subset (no HTML injection): headings, bullets, paragraphs. */
export function renderMarkdown(markdown: string, onCite?: (n: number) => void) {
  const blocks: Block[] = []
  let paragraph: string[] = []
  const flush = () => { if (paragraph.length) { blocks.push({ type: 'p', text: paragraph.join(' ') }); paragraph = [] } }
  markdown.split(/\r?\n/).forEach(line => {
    const value = line.trim()
    if (!value) { flush(); return }
    const heading = value.match(/^#{1,4}\s+(.+)$/)
    if (heading) { flush(); blocks.push({ type: 'h', text: heading[1] }); return }
    if (/^\*\*[^*]{2,45}\*\*/.test(value)) flush()   // a bold label ("**Analysis:**") starts its own paragraph
    const bullet = value.match(/^[-*•]\s+(.+)$/)
    if (bullet) { flush(); blocks.push({ type: 'li', text: bullet[1] }); return }
    paragraph.push(value)
  })
  flush()
  return (
    <div className="rich-reading">
      {blocks.map((b, i) =>
        b.type === 'h' ? <h3 key={i}>{inline(b.text, onCite)}</h3>
        : b.type === 'li' ? <div className="rich-list-item" key={i}><span>•</span><p>{inline(b.text, onCite)}</p></div>
        : <p key={i}>{inline(b.text, onCite)}</p>)}
    </div>
  )
}

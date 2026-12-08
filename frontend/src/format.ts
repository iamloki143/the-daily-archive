export function formatDate(iso: string): string {
  const d = new Date(iso)
  if (!iso || Number.isNaN(d.getTime())) return iso || ''
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}
export function shortDate(iso: string): string {
  const d = new Date(iso)
  if (!iso || Number.isNaN(d.getTime())) return iso || ''
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
}
export function cleanExcerpt(text: string): string {
  return (text || '').replace(/\s*continue reading\.{0,3}$/i, '').trim()
}
export const PLACEHOLDER_EXCERPT = "Open the publisher's original report for the full story."
export function hasRealExcerpt(text: string): boolean {
  return !!text && text.trim() !== PLACEHOLDER_EXCERPT
}

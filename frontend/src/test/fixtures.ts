import type { Article } from '../types'
export const art = (id: number, over: Partial<Article> = {}): Article => ({
  id, category: 'Football', headline: `Headline number ${id}`, subheading: '', content: `Excerpt for story ${id} with real words.`,
  image_url: `https://img.example.com/${id}.jpg`, image_credit: 'Image: BBC Sport', source_name: 'BBC Sport',
  source_url: `https://publisher.example.com/${id}`, published_at: '2026-12-05T20:00:00+00:00', event_date: '', ai_explanation: '',
  detailed_summary: '', detailed_summary_basis: '', is_video: false, is_demo: false, bookmarked: false, ...over,
})

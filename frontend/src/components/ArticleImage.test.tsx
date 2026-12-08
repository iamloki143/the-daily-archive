import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import ArticleImage, { resetRecoveryForTests } from './ArticleImage'
import { FrontPage } from './StoryCards'
import { art } from '../test/fixtures'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, api: { recoverImage: vi.fn().mockResolvedValue({ found: false, image_url: '' }) } }
})
beforeEach(() => resetRecoveryForTests())

describe('article images', () => {
  it('uses the story\'s own image, lazily loaded', () => {
    render(<ArticleImage article={art(4)} />)
    const img = screen.getByRole('img') as HTMLImageElement
    expect(img.src).toBe('https://img.example.com/4.jpg')
    expect(img).toHaveAttribute('loading', 'lazy')
  })

  it('missing images get a typographic placeholder specific to the story, not a shared photo', () => {
    render(<>
      <ArticleImage article={art(1, { image_url: '', headline: 'Alpha story', category: 'Football' })} />
      <ArticleImage article={art(2, { image_url: '', headline: 'Zulu story', category: 'Technology', source_name: 'The Hindu' })} />
    </>)
    const ph = screen.getAllByTestId('image-placeholder')
    expect(ph).toHaveLength(2)
    expect(ph[0].textContent).not.toEqual(ph[1].textContent)
    expect(ph[0].className).not.toEqual(ph[1].className)
    expect(document.querySelectorAll('img')).toHaveLength(0)
  })

  it('a feed of articles renders a distinct image per story (no global reuse)', () => {
    const list = [1, 2, 3, 4, 5, 6, 7].map(i => art(i, { headline: `Story ${i}`, category: i % 2 ? 'Football' : 'Technology' }))
    render(<FrontPage articles={list} onOpen={() => undefined} onBookmark={() => undefined} />)
    const srcs = [...document.querySelectorAll('img')].map(i => i.getAttribute('src'))
    expect(srcs).toHaveLength(7)
    expect(new Set(srcs).size).toBe(7)
    expect(screen.getByTestId('lead-story')).toHaveTextContent('Story 1')
    expect(screen.getAllByText(/DESK/).length).toBeGreaterThan(0)
  })
})

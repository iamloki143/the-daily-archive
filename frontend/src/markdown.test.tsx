import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderMarkdown } from './markdown'

describe('renderMarkdown', () => {
  it('renders headings, bullets, bold and citation links without injecting HTML', async () => {
    const onCite = vi.fn()
    render(renderMarkdown('## Heading\n**Bold** fact [2]. <script>alert(1)</script>\n- item', onCite))
    expect(screen.getByRole('heading', { name: 'Heading' })).toBeInTheDocument()
    expect(screen.getByText('Bold').tagName).toBe('STRONG')
    expect(document.querySelector('script')).toBeNull()
    await userEvent.click(screen.getByRole('link', { name: '2' }))
    expect(onCite).toHaveBeenCalledWith(2)
  })
})

describe('labelled sections', () => {
  it('puts each bold label on its own paragraph', () => {
    const { container } = render(renderMarkdown('**From the sources:** A fact [1].\n**Analysis:** This suggests more.\n**Not confirmed:** Nothing else.'))
    expect(container.querySelectorAll('p')).toHaveLength(3)
  })
})

import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import ErrorBoundary from './ErrorBoundary'

function Bomb({ explode }: { explode: boolean }) {
  if (explode) throw new Error('render failure')
  return <p>all good</p>
}

describe('ErrorBoundary', () => {
  it('shows a recoverable message instead of blanking the app, and can retry', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    let blow = true
    const Wrapper = () => { const [, force] = useState(0); return <div><button onClick={() => { blow = false; force(x => x + 1) }}>fix</button><ErrorBoundary label="Custom text."><Bomb explode={blow} /></ErrorBoundary></div> }
    const user = userEvent.setup()
    render(<Wrapper />)
    expect(screen.getByRole('alert')).toHaveTextContent('This section hit a problem.')
    expect(screen.getByRole('alert')).toHaveTextContent('Custom text.')
    await user.click(screen.getByRole('button', { name: 'fix' }))
    await user.click(screen.getByRole('button', { name: 'TRY AGAIN' }))
    expect(screen.getByText('all good')).toBeInTheDocument()
  })
})

import { Component, type ReactNode } from 'react'

type Props = { children: ReactNode; label?: string }
type State = { failed: boolean }

/** A render error in one section must never blank the whole newspaper. */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }
  static getDerivedStateFromError(): State { return { failed: true } }
  componentDidCatch(error: unknown) { console.error('Section crashed:', error) }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="empty" role="alert">
        <h3>This section hit a problem.</h3>
        <p>{this.props.label ?? 'Something went wrong while drawing this page.'} The rest of the paper is unaffected.</p>
        <button className="solid-btn" onClick={() => this.setState({ failed: false })}>TRY AGAIN</button>
      </div>
    )
  }
}

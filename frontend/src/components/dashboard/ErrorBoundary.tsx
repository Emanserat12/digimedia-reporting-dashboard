import { Component, type ErrorInfo, type ReactNode } from 'react'
import { RotateCcw, TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { DEV_BUILD } from '@/services/api'

interface ErrorBoundaryProps {
  children: ReactNode
  onReset: () => void
}

interface ErrorBoundaryState {
  error: Error | null
}

/** A render failure shows what happened and a way out, never a blank page. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Dashboard render failed', error, info.componentStack)
  }

  private reset = () => {
    this.setState({ error: null })
    this.props.onReset()
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="mx-auto my-12 flex max-w-lg flex-col items-start gap-4 rounded-xl border bg-card p-6" role="alert">
        <TriangleAlert className="size-6 text-destructive" aria-hidden />
        <div className="space-y-1">
          <h2 className="text-lg font-semibold">This report could not be displayed</h2>
          <p className="text-sm text-muted-foreground">
            The data arrived in a shape this page did not expect.{' '}
            {DEV_BUILD ? 'This usually means the API needs a restart after an update.' : 'Refresh the page; if it happens again, contact DigiMediaGrow.'}
          </p>
          <p className="rounded-md bg-muted px-2 py-1 font-mono text-xs text-muted-foreground">{error.message}</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => window.location.reload()}>
            <RotateCcw data-icon="inline-start" />
            Reload
          </Button>
          <Button size="sm" variant="outline" onClick={this.reset}>
            Upload a file
          </Button>
        </div>
      </div>
    )
  }
}

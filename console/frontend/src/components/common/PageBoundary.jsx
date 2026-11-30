import { Component, lazy } from 'react'
import { AlertTriangle } from 'lucide-react'

const RELOADED = 'nomad_reloaded_for_page'

function recentlyReloaded() {
  try {
    return Date.now() - Number(sessionStorage.getItem(RELOADED) || 0) < 30000
  } catch {
    return true          // no storage: never risk a reload loop
  }
}

// A page whose code is fetched the first time it is opened. After an upgrade
// the file names change and the old ones are gone, so a tab left open asks
// for files that no longer exist: it reloads once (for the new page list)
// rather than showing nothing. A second failure within 30 s is shown.
export function page(load, name) {
  return lazy(() =>
    load()
      .then((m) => ({ default: name ? m[name] : m.default }))
      .catch((err) => {
        if (!recentlyReloaded()) {
          try { sessionStorage.setItem(RELOADED, String(Date.now())) } catch { /* shown below */ }
          window.location.reload()
          return new Promise(() => {})
        }
        err.pageDownload = true
        throw err
      }))
}

// Keeps the menu and header when a page fails: a page that could not be
// downloaded, or one that broke while drawing, says so in its place.
export class PageBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('Page failed:', error, info?.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-border bg-card p-8 text-center">
        <AlertTriangle className="mx-auto h-6 w-6 text-amber-500" />
        <p className="mt-3 text-sm font-medium">
          {error.pageDownload ? 'This page could not be downloaded.' : 'This page ran into a problem.'}
        </p>
        <p className="mt-1 text-sm text-muted-foreground">
          {error.pageDownload
            ? 'Check the connection, then reload.'
            : 'Reloading usually clears it. If it keeps happening, tell us under Report Issue.'}
        </p>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="mt-4 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent"
        >
          Reload
        </button>
      </div>
    )
  }
}

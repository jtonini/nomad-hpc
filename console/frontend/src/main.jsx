// First: under /demo, the pages' API calls, router and keeping (1.87.0).
import { BASE, here, route } from './lib/base'
import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ThemeProvider } from './hooks/useTheme'
import App from './App'
import { forgetAnswers } from './hooks/useApi'
import { READ_ONLY, backToOwnView, viewingAs } from './lib/session'
import { endedWhy, rememberWhy, sessionOf } from './lib/sessionKeeper'
import './index.css'

// Every request to the Console's API carries the session token. Installed once
// here so that every caller — useApi and the pages that call fetch directly —
// is covered without each having to remember. A 401 means the session is gone
// or never existed, so the stored credentials are cleared and the login screen
// returns, rather than pages silently rendering empty.
const originalFetch = window.fetch.bind(window)
// /view-as/stop: a session already ended (in another tab) is simply over.
const OPEN_ROUTES = ['/api/auth/login', '/api/auth/status', '/api/auth/sso/', '/api/auth/demo', '/api/auth/view-as/stop']
window.fetch = async (input, init = {}) => {
  const url = typeof input === 'string' ? input : input.url
  const path = url.startsWith(window.location.origin)
    ? url.slice(window.location.origin.length) : url
  if (!path.startsWith('/api')) return originalFetch(input, init)

  const headers = new Headers(
    init.headers || (typeof input === 'string' ? undefined : input.headers))
  const token = localStorage.getItem('nomad_token')
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  // A change saved (anything but a read): answers kept by useApi may be out
  // of date, so pages ask again rather than show them. Forgotten as it is
  // sent and again once it is done, so a read that crossed it is not kept.
  const method = (init.method || (typeof input === 'string' ? 'GET' : input.method) || 'GET').toUpperCase()
  // X-Nomad-Reads: a POST that only reads (the Submit page asking a cluster
  // to list a folder, fix 75); it changes nothing here, so answers are kept.
  const writes = method !== 'GET' && method !== 'HEAD' && headers.get('X-Nomad-Reads') !== '1'
  // Viewing as someone (fix 57): nothing is sent that would change
  // something (the server refuses it too); the page says so at once.
  if (writes && viewingAs() && !path.startsWith('/api/auth/view-as/stop') && !path.startsWith('/api/auth/logout')) {
    return new Response(JSON.stringify({ detail: READ_ONLY }),
                        { status: 403, headers: { 'Content-Type': 'application/json' } })
  }
  if (writes) forgetAnswers()
  let response
  try {
    response = await originalFetch(input, { ...init, headers })
  } finally {
    if (writes) forgetAnswers()
  }

  // A 401 for a token this tab no longer holds (another tab signed in, or
  // went back from View as, meanwhile): the session there is now is shown,
  // not wiped.
  // The page's own session requests (renewing, signing out: fix 77) decide
  // for themselves what a refusal means.
  if (headers.get('X-Nomad-Session') === '1') return response
  const sent = (headers.get('Authorization') || '').replace(/^Bearer /, '')
  if (response.status === 401 && sent !== (localStorage.getItem('nomad_token') || '')) {
    window.location.reload()
    return response
  }
  if (response.status === 401 && !OPEN_ROUTES.some((r) => path.startsWith(r))) {
    // A View as session that ran out or was ended (fix 57): back to the
    // administrator's own, on Settings, not to the sign-in page -- nor
    // the viewed person's page reloaded as the administrator.
    if (!backToOwnView()) {
      rememberWhy(endedWhy())
      localStorage.removeItem('nomad_token')
      localStorage.removeItem('nomad_user')
      window.location.reload()
    }
  }
  return response
}

// Another tab signed in or out, or started or ended View as: this one shows
// the session there is now, rather than a banner (or forms) for one that
// is gone.
// A View as that ended in another tab ends here on Settings too, as there.
const viewingAtLoad = Boolean(viewingAs())
window.addEventListener('storage', (e) => {
  if (e.key !== 'nomad_token' && e.key !== null) return
  // The same session renewed in another tab (fix 77): nothing to show anew.
  if (e.key === 'nomad_token' && e.newValue && sessionOf(e.oldValue) === sessionOf(e.newValue)) return
  if (viewingAtLoad && !viewingAs() && localStorage.getItem('nomad_token')) window.location.assign(here('/settings'))
  else window.location.reload()
})

// The corridor display (fix 99): its own full-screen page, outside the
// Console's menu and sign-in (its screen has a key; an administrator's
// preview, the session as usual).
const DisplayPage = React.lazy(() => import('./pages/DisplayPage'))
// nomad init --web (1.72.0): the setup app on a lab's machine serves /setup alone.
const SetupPage = React.lazy(() => import('./pages/SetupPage'))
// nomad app (1.86.0): NØMAÐ's app, from its icon, serves /app alone.
const AppPage = React.lazy(() => import('./pages/AppPage'))

// A visitor's demo (1.87.0): a quiet mark, in a corner, that this is one.
// Leaving frees the visitor's copy for the next (it ends by itself too).
const leaveDemo = async (e) => {
  e.preventDefault()
  try { await fetch('/demo/_end', { method: 'POST', credentials: 'same-origin' }) } catch { /* it ends by itself */ }
  window.location.assign('/')
}

const DemoMark = () => (
  <div className="fixed bottom-3 right-3 z-50 rounded-full border border-border bg-card/90 px-3 py-1 text-xs text-muted-foreground shadow-sm backdrop-blur">
    A demo, with made-up people · <a href="/" onClick={leaveDemo} className="underline hover:text-foreground">leave it</a>
  </div>
)

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    {route() === '/display' ? (
      <React.Suspense fallback={null}><DisplayPage /></React.Suspense>
    ) : route() === '/setup' ? (
      <ThemeProvider><React.Suspense fallback={null}><SetupPage /></React.Suspense></ThemeProvider>
    ) : !BASE && window.location.pathname === '/app' ? (
      <ThemeProvider><React.Suspense fallback={null}><AppPage /></React.Suspense></ThemeProvider>
    ) : (
      <BrowserRouter basename={BASE || undefined}>
        <ThemeProvider>
          <App />
          {BASE && <DemoMark />}
        </ThemeProvider>
      </BrowserRouter>
    )}
  </React.StrictMode>
)

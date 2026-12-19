import { here } from '@/lib/base'
import { useEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Loader2, LogIn, Wrench } from 'lucide-react'
import { useTheme } from '@/hooks/useTheme'
import hero from '@/assets/nomad-hero.webp'
import { saveSession, sitePath } from '@/lib/session'
import { takeWhy } from '@/lib/sessionKeeper'

const API = '/api'
const STATE_KEY = 'nomad_sso_state'

// What the server's campus sign-in route can answer instead of a code. It
// sends one of these words, never free text, so nothing from the request is
// ever shown back.
const SSO_ERRORS = {
  off: 'Campus sign-in is not turned on for this Console.',
  proxy: "Campus sign-in works only through the Console's web address.",
  state: 'That sign-in did not start from this page. Sign in again.',
  domain: 'That account is not one this Console accepts. Sign in with your university account.',
  name: 'The sign-in service sent a name this Console cannot use. Ask the Console\'s administrator.',
  local: 'That name belongs to one of the Console\'s own accounts, which signs in with its password.',
  busy: 'Too many sign-ins at once. Try again in a minute.',
  unavailable: 'The university directory did not answer. Try again in a minute.',
  expired: 'This sign-in has expired or was already used. Sign in again.',
}

function randomState() {
  const bytes = new Uint8Array(24)
  window.crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}


async function errorText(res, fallback) {
  try {
    const data = await res.json()
    return typeof data.detail === 'string' ? data.detail : fallback
  } catch {
    return fallback        // a web server's own error page, not the Console's
  }
}

// Back from the web server's sign-in at /sso-complete#code=...&state=...: the
// code is exchanged for a session only if this browser started the sign-in
// (the state it stored before leaving comes back unchanged). The fragment is
// removed from the address bar and history before anything else.
let ssoFinishing = false

function useSsoReturn(setError) {
  const [finishing, setFinishing] = useState(window.location.pathname === '/sso-complete')
  useEffect(() => {
    if (window.location.pathname !== '/sso-complete' || ssoFinishing) return
    ssoFinishing = true
    const params = new URLSearchParams(window.location.hash.slice(1))
    window.history.replaceState(null, '', '/')
    const expected = sessionStorage.getItem(STATE_KEY)
    sessionStorage.removeItem(STATE_KEY)
    const code = params.get('code')
    const state = params.get('state')
    const fail = (key) => { setError(SSO_ERRORS[key] || SSO_ERRORS.expired); setFinishing(false) }
    if (params.get('error')) return fail(params.get('error'))
    if (!code || !state || !expected || state !== expected) return fail('state')
    fetch(`${API}/auth/sso/exchange`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, state }),
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(await errorText(res, SSO_ERRORS.expired))
        saveSession(await res.json())
        // Back where a save asked to confirm it was you (fix 78), else Home.
        let after = '/'
        try {
          const want = sessionStorage.getItem('nomad_after_signin') || ''
          sessionStorage.removeItem('nomad_after_signin')
          after = sitePath(want) || '/'
        } catch { /* Home */ }
        window.location.replace(here(after))
      })
      .catch((err) => { setError(err.message); setFinishing(false) })
  }, [setError])
  return finishing
}

export function LoginPage({ onLogin }) {
  const w = useWords()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  // Why this page is shown, once (fix 77): signed out after a while unused,
  // or the session reached its end.
  const [why] = useState(takeWhy)
  const [loading, setLoading] = useState(false)
  const [status, setStatus] = useState(null)
  const [brand, setBrand] = useState(null)
  const [logoFailed, setLogoFailed] = useState(false)
  const finishing = useSsoReturn(setError)
  const leaving = useRef(false)
  const [offer, setOffer] = useState(null)
  const { theme } = useTheme()

  useEffect(() => {
    fetch(`${API}/auth/status`)
      .then((r) => (r.ok ? r.json() : {}))
      .then(setStatus)
      .catch(() => setStatus({}))
    // The institution's name and logo ([console.branding] in nomad.toml).
    fetch(`${API}/branding`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setBrand)
      .catch(() => setBrand(null))
    // The hub's demo for visitors from campus (1.87.0), when it is on: one quiet line.
    fetch(`${API}/auth/demo-offer`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setOffer(d?.offer ? d.url : null))
      .catch(() => setOffer(null))
  }, [])

  // A logo drawn for white paper sits on a white plate in the dark theme,
  // unless the institution gave a version for dark backgrounds.
  const darkLogo = theme === 'dark' && brand?.logo_dark
  const logoSrc = logoFailed ? null
    : darkLogo ? `${API}/branding/logo?variant=dark` : brand?.logo ? `${API}/branding/logo` : null
  const plate = theme === 'dark' && !darkLogo

  const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }
  const sso = !!status?.sso
  const passwords = status ? (status.password || 'on') : null      // on | local | off

  // The demo's people (fix 57): one click each, on a demo only. A demo has
  // no passwords, and no session of its own to have been ended (1.73.1).
  const cast = Array.isArray(status?.demo) ? status.demo : []
  const demo = cast.length > 0
  const signInAs = async (who) => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetch(`${API}/auth/demo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: who }),
      })
      if (!res.ok) throw new Error(await errorText(res, 'Sign-in failed'))
      const data = await res.json()
      saveSession(data)
      onLogin(data.user)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const startSso = () => {
    if (leaving.current) return
    leaving.current = true
    const state = randomState()
    sessionStorage.setItem(STATE_KEY, state)
    window.location.assign(`${API}/auth/sso/start?state=${state}`)
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!username || !password) return
    setLoading(true)
    setError(null)

    try {
      const res = await fetch(`${API}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      })

      if (!res.ok) throw new Error(await errorText(res, 'Login failed'))

      const data = await res.json()
      saveSession(data)
      onLogin(data.user)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background px-4 py-8">
      {/* One column on a phone; on a wider screen (1.73.1) the Console and
          the institution on the left, signing in on the right, so the page
          fits a screen without scrolling. */}
      <div className={`w-full max-w-sm space-y-6 md:grid md:items-center md:gap-10 md:space-y-0 ${
        demo ? 'md:max-w-5xl md:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]'
             : 'md:max-w-3xl md:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]'}`}>
        {/* Logo — hero banner (contains the NØMAÐ wordmark), with what the
            name stands for under the wordmark (styles in index.css) */}
        <div className="text-center space-y-3">
          <div className="relative">
            <img
              src={hero}
              alt="NØMAÐ"
              width="768"
              height="432"
              decoding="async"
              fetchpriority="high"
              className="w-full h-auto rounded-lg border border-border"
            />
            <div className="nomad-type nomad-tagline">
              <span aria-hidden="true">
                <b>N</b><b>Ø</b>de <b>M</b>onitoring <b>A</b>nd <b>Ð</b>iagnostics
              </span>
              <span className="sr-only">Node Monitoring And Diagnostics</span>
            </div>
          </div>
          <div className="nomad-type text-[12px] tracking-[0.5em] text-foreground">CONSOLE</div>
          {(brand?.institution || logoSrc) && (
            // Room around the logo, as institutions' brand rules ask (often
            // a third of its width), and big enough to read: 64 px tall.
            <div className="flex items-center justify-center gap-6 py-2">
              {logoSrc && (
                <img
                  src={logoSrc}
                  alt={brand?.institution ? '' : 'Institution logo'}
                  onError={() => setLogoFailed(true)}
                  className={plate ? 'h-[4.75rem] w-auto rounded-md bg-white p-1.5' : 'h-16 w-auto'}
                />
              )}
              {brand?.institution && (
                <div className="text-left leading-tight">
                  <div className="text-sm font-semibold text-foreground">{brand.institution}</div>
                  {(brand.units || (brand.unit ? [brand.unit] : [])).map((line, i) => (
                    <div key={i} className="text-xs text-muted-foreground mt-0.5">{line}</div>
                  ))}
                </div>
              )}
            </div>
          )}
          {/* Where signing in leads (fix 105): [console.branding] about, or the Console's own words. */}
          {/* (In the demo each person's card says it, so a phone skips this.) */}
          {!finishing && brand?.about?.length > 0 && (
            <div className={`text-left rounded-lg border border-border/70 px-4 py-3 ${demo ? 'hidden md:block' : ''}`}>
              <p className="text-xs text-muted-foreground mb-1.5">With your account you see:</p>
              <ul className="space-y-1 text-xs text-foreground/90">
                {brand.about.map((line) => (
                  <li key={line} className="flex gap-2">
                    <span aria-hidden="true" className="mt-[0.4rem] h-1 w-1 shrink-0 rounded-full bg-brand-500" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        {finishing || !status ? (
          <div className="flex items-center justify-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-5 w-5 animate-spin" />
            {finishing && 'Finishing sign-in…'}
          </div>
        ) : (
          <div className="rounded-lg border border-border bg-card p-6 space-y-4">
            {demo ? (
              <div className="space-y-3">
                <div>
                  <p className="text-sm font-semibold">A demo: sign in as one of its people</p>
                  <p className="text-xs text-muted-foreground">Made-up people and machines, from <code>nomad demo</code>. Each sees the Console as that person would; none has a password.</p>
                </div>
                <ul className="grid gap-2 sm:grid-cols-2" aria-label="The demo's people">
                  {cast.map((p) => (
                    <li key={p.user}>
                      <button type="button" disabled={loading} onClick={() => signInAs(p.user)}
                        className="flex h-full w-full flex-col items-start rounded-md border border-border px-3 py-2 text-left hover:bg-accent disabled:opacity-60">
                        <span>
                          <span className="text-sm font-medium">{p.label}</span>
                          <span className="ml-2 font-mono text-xs text-muted-foreground">{p.user}</span>
                        </span>
                        {p.about && <span className="block text-xs text-muted-foreground">{p.about}</span>}
                      </button>
                    </li>
                  ))}
                </ul>
                {status.demo_setup && (
                  <a href={here(status.demo_setup)}
                     className="flex items-start gap-3 rounded-md border border-brand-500/50 bg-brand-500/5 px-3 py-2.5 hover:bg-brand-500/10">
                    <Wrench className="mt-0.5 h-4 w-4 shrink-0 text-brand-500" aria-hidden="true" />
                    <span>
                      <span className="text-sm font-medium">Set nomad up: try it on the demo's machines</span>
                      <span className="block text-xs text-muted-foreground">The pages a PI goes through to set nomad up for a lab, on the Grace Lab's made-up machines. Nothing is written.</span>
                    </span>
                  </a>
                )}
              </div>
            ) : (
              <p className="text-sm font-semibold">Sign in to your account</p>
            )}
            {sso && (
              <button
                onClick={startSso}
                className="w-full flex items-center justify-center gap-2 rounded-md bg-brand-500 px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-600 transition-colors"
              >
                <LogIn className="h-4 w-4 shrink-0" />
                {status.sso_label || 'Sign in with your university account'}
              </button>
            )}

            {why && !error && !demo && (
              <div role="status" className="text-sm rounded-md border border-border bg-muted/40 px-3 py-2">
                {why}
              </div>
            )}

            {error && (
              <div className="text-sm text-red-400 bg-red-500/10 rounded-md px-3 py-2">
                {error}
              </div>
            )}

            {passwords !== 'off' && !demo && (
              <form onSubmit={handleSubmit} className="space-y-4">
                {sso && <div className="border-t border-border" />}
                {passwords === 'local' && (
                  <p className="text-xs text-muted-foreground">
                    The Console's own accounts only. University passwords are not taken here.
                  </p>
                )}
                <div>
                  <label className="text-sm text-muted-foreground">Username</label>
                  <input
                    type="text"
                    value={username}
                    onChange={e => setUsername(e.target.value)}
                    className="w-full mt-1.5 rounded-md border border-border px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
                    style={inputStyle}
                    placeholder={passwords === 'local' ? 'admin' : cap(w.username)}
                    autoComplete="username"
                    autoFocus={!sso}
                  />
                </div>

                <div>
                  <label className="text-sm text-muted-foreground">Password</label>
                  <input
                    type="password"
                    value={password}
                    onChange={e => setPassword(e.target.value)}
                    className="w-full mt-1.5 rounded-md border border-border px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
                    style={inputStyle}
                    placeholder="Password"
                    autoComplete="current-password"
                  />
                </div>

                <button
                  type="submit"
                  disabled={loading || !username || !password}
                  className={sso
                    ? 'w-full flex items-center justify-center gap-2 rounded-md border border-border px-4 py-2.5 text-sm font-medium hover:bg-accent disabled:opacity-50 transition-colors'
                    : 'w-full flex items-center justify-center gap-2 rounded-md bg-brand-500 px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50 transition-colors'}
                >
                  {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                  {!sso ? 'Sign In' : passwords === 'local' ? 'Sign in with a Console account' : 'Sign in with a password'}
                </button>
              </form>
            )}

            {!sso && passwords === 'off' && !demo && (
              <p className="text-sm text-muted-foreground">
                Sign-in is not available from this address right now. If this keeps happening, tell
                the Console's administrator.
              </p>
            )}

            {offer && !demo && (
              <p className="pt-1 text-center text-xs text-muted-foreground">
                Curious? <a href={offer} className="font-medium text-brand-400 underline underline-offset-2 hover:decoration-2">Try a demo</a> with made-up people.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

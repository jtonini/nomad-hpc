// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// /welcome#TOKEN (fix 151): someone invited sets their own password, once.
// Shown without signing in. The token is taken from the address and the
// address cleaned at once, so it isn't left in the bar or the history.
import { here } from '@/lib/base'
import { useEffect, useState } from 'react'
import { CheckCircle2, Loader2 } from 'lucide-react'
import { passwordProblem, tokenFromHash, untilWords } from '@/lib/invites'

let taken = null                      // read once, before the address is cleaned

export function WelcomePage() {
  const [token] = useState(() => {
    if (taken === null) {
      taken = tokenFromHash(window.location.hash)
      if (window.location.hash) window.history.replaceState(null, '', '/welcome')
    }
    return taken
  })
  const [who, setWho] = useState(null)
  const [error, setError] = useState(null)
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)

  useEffect(() => {
    if (!token) { setError("This address has no invitation in it. Open the whole link you were sent."); return }
    fetch('/api/auth/invite/check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }),
    })
      .then(async (r) => {
        const d = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
        setWho(d)
      })
      .catch((e) => setError(e.message))
  }, [token])

  const min = who?.min_password || 12
  const problem = passwordProblem(password, again, min)

  const submit = async (e) => {
    e.preventDefault()
    if (problem || password !== again) return
    setBusy(true)
    setError(null)
    try {
      const r = await fetch('/api/auth/invite/accept', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, password }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
      setDone(d.username)
      setPassword('')
      setAgain('')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const input = 'w-full mt-1.5 rounded-md border border-border bg-background px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500'
  return (
    <main className="flex min-h-screen items-center justify-center bg-background px-4 py-10 text-foreground">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center space-y-1">
          <h1 className="nomad-type text-2xl tracking-[0.3em]">NØMAÐ</h1>
          <p className="text-sm text-muted-foreground">Set your password for the Console</p>
        </div>
        <div className="rounded-lg border border-border bg-card p-6 space-y-4">
          {done ? (
            <div className="space-y-3 text-sm" role="status">
              <p className="flex items-center gap-2 font-medium">
                <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden="true" /> Your password is set, {done}.
              </p>
              <p className="text-muted-foreground">Sign in with your username and the password you just chose.</p>
              <a href={here('/')} className="block w-full rounded-md bg-brand-500 px-4 py-2.5 text-center text-sm font-medium text-white hover:bg-brand-600">
                Sign in
              </a>
            </div>
          ) : error && !who ? (
            <p className="text-sm text-red-400" role="alert">{error}</p>
          ) : !who ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Checking the link…</p>
          ) : (
            <form onSubmit={submit} className="space-y-4">
              <p className="text-sm">
                For <b>{who.username}</b>. This link works once, {untilWords(who.expires)}.
              </p>
              <input type="text" value={who.username} autoComplete="username" readOnly hidden />
              <label className="block text-sm text-muted-foreground">
                Password
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                       autoComplete="new-password" autoFocus className={input} aria-describedby="pw-rule" />
              </label>
              <label className="block text-sm text-muted-foreground">
                The same again
                <input type="password" value={again} onChange={(e) => setAgain(e.target.value)}
                       autoComplete="new-password" className={input} />
              </label>
              <p id="pw-rule" className={problem ? 'text-xs text-amber-600 dark:text-amber-400' : 'text-xs text-muted-foreground'}>
                {problem || `At least ${min} characters. Only you will know it.`}
              </p>
              {error && <p className="text-sm text-red-400" role="alert">{error}</p>}
              <button type="submit" disabled={busy || !password || password !== again || Boolean(problem)}
                      className="w-full flex items-center justify-center gap-2 rounded-md bg-brand-500 px-4 py-2.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
                {busy && <Loader2 className="h-4 w-4 animate-spin" />} Set my password
              </button>
            </form>
          )}
        </div>
      </div>
    </main>
  )
}

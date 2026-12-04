// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Admin > Shell (nomad 1.69.0): a terminal on a machine, as that machine's
// admin account, for administrators. [console.shell] in nomad.toml turns it
// on and names the machines. Each administrator has a key of their own for
// it, made here and locked with their Console password; the install kit puts
// it on the machines. Every shell asks the password again; each wrong one is
// emailed to staff, and after three in a row the page rests for 15 minutes.
import { useCallback, useEffect, useState } from 'react'
import {
  AlertTriangle, CheckCircle2, CircleHelp, Copy, KeyRound, Loader2, RefreshCw, Terminal, XCircle,
} from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { detailOf, stateOf } from '@/lib/shell'
import { ShellTerminal } from '@/components/ShellTerminal'

const TONE = {
  ok: { cls: 'text-emerald-500 border-emerald-500/40', Icon: CheckCircle2 },
  warn: { cls: 'text-amber-500 border-amber-500/40', Icon: AlertTriangle },
  bad: { cls: 'text-red-500 border-red-500/50', Icon: XCircle },
  muted: { cls: 'text-muted-foreground border-border', Icon: CircleHelp },
}

function Badge({ answer, checking }) {
  if (checking && !answer) {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />Asking…
      </span>
    )
  }
  const s = stateOf(answer)
  if (!s) return null
  const t = TONE[s.tone] || TONE.muted
  return (
    <span title={s.help} className={cn('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs', t.cls)}>
      <t.Icon className="h-3.5 w-3.5" aria-hidden="true" />{s.label}
    </span>
  )
}

async function post(url, body) {
  const res = await fetch(`/api/admin/shell${url}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const d = detailOf(data, res.status)
    const err = new Error(d.text)
    err.code = d.code
    err.status = res.status
    throw err
  }
  return data
}

// Your Console password, asked inline (and the previous one, when the key is
// still locked with it).
function Ask({ title, action, previous, onSubmit, onCancel }) {
  const [password, setPassword] = useState('')
  const [before, setBefore] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onSubmit(password, before)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
      setPassword('')
      setBefore('')
    }
  }
  return (
    <form onSubmit={submit} aria-label={title}
          className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
      <p className="flex items-center gap-2"><KeyRound className="h-4 w-4 text-amber-500" aria-hidden="true" />{title}</p>
      {previous && (
        <p className="text-xs">
          Your key is still locked with your <strong>previous</strong> password (it was changed somewhere else).
          Type both once; the key then opens with your current one.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <label className="sr-only" htmlFor="shell-password">Your Console password</label>
        <input id="shell-password" type="password" autoComplete="current-password" autoFocus value={password}
               onChange={(e) => setPassword(e.target.value)} placeholder="Your Console password"
               className="w-60 rounded-md border border-border bg-background px-2 py-1 text-sm" />
        {previous && (
          <>
            <label className="sr-only" htmlFor="shell-previous">Your previous password</label>
            <input id="shell-previous" type="password" autoComplete="off" value={before}
                   onChange={(e) => setBefore(e.target.value)} placeholder="Your previous password"
                   className="w-60 rounded-md border border-border bg-background px-2 py-1 text-sm" />
          </>
        )}
        <button type="submit" disabled={busy || !password || (previous && !before)}
                className="rounded-md bg-brand-500 px-3 py-1 text-xs font-medium text-white disabled:opacity-50">
          {busy ? 'Checking…' : action}
        </button>
        <button type="button" onClick={onCancel} className="text-xs text-muted-foreground hover:underline">Cancel</button>
      </div>
      <p className="text-xs text-muted-foreground">Staff are emailed about each wrong password (without your name).</p>
      {error && <p className="text-xs text-red-500" role="alert">{error}</p>}
    </form>
  )
}

function KeyCard({ data, onChanged }) {
  const [asking, setAsking] = useState(false)
  const [copied, setCopied] = useState(false)
  const key = data.key
  const make = async (password) => {
    await post('/key', { password, replace: Boolean(key) })
    setAsking(false)
    onChanged()
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(key.public)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { /* the text is on the page to select */ }
  }
  return (
    <section aria-labelledby="shell-key" className="space-y-3 rounded-lg border border-border bg-card p-4">
      <h2 id="shell-key" className="text-sm font-semibold">Your key for shells</h2>
      {!data.can_have_key ? (
        <p className="text-sm text-muted-foreground">
          This Console can't ask for your password again (you sign in with the campus sign-in), so it can't keep a
          shell key for you.
        </p>
      ) : key?.broken ? (
        <p className="text-sm text-red-500">Your key's file can't be read. Make a new one.</p>
      ) : key ? (
        <div className="space-y-2 text-sm">
          <p>
            <span className="text-muted-foreground">Fingerprint </span>
            <span className="break-all font-mono text-xs">{key.fingerprint}</span>
            {key.created && <span className="text-muted-foreground"> · made {key.created.slice(0, 10)}</span>}
          </p>
          <p className="text-muted-foreground">
            Locked with your Console password: the Console can't use it without you. The install kit puts its public
            half on each machine (it finds it on the hub, marked <span className="font-mono text-xs">{data.key_comment}</span>).
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={copy}
                    className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">
              <Copy className="h-3 w-3" aria-hidden="true" />{copied ? 'Copied' : 'Copy the public key'}
            </button>
            {!asking && (
              <button type="button" onClick={() => setAsking(true)}
                      className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">
                Make a new key
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-2 text-sm">
          <p className="text-muted-foreground">
            You need a key of your own for shells, made once. It stays on the hub, locked with your Console password.
            Then the install kit puts it on each machine.
          </p>
          {!asking && (
            <button type="button" onClick={() => setAsking(true)}
                    className="rounded-md bg-brand-500 px-3 py-1.5 text-xs font-medium text-white">
              Set up my key
            </button>
          )}
        </div>
      )}
      {asking && (
        <Ask title={key ? 'A new key replaces this one, and has to be installed again on every machine.'
                        : 'Your Console password locks your new key.'}
             action={key ? 'Make a new key' : 'Set up my key'} onSubmit={make} onCancel={() => setAsking(false)} />
      )}
    </section>
  )
}

export function ShellPage() {
  const { data, loading, error, refetch } = useApi('/admin/shell')
  const [states, setStates] = useState(null)
  const [checking, setChecking] = useState(false)
  const [asking, setAsking] = useState(null)          // { machine, previous }
  const [open, setOpen] = useState(null)              // { ticket, session }
  const [ended, setEnded] = useState(null)

  const check = useCallback(async (fresh = false) => {
    setChecking(true)
    try {
      const res = await fetch(`/api/admin/shell/status${fresh ? '?fresh=true' : ''}`)
      const d = await res.json().catch(() => null)
      setStates(res.ok ? d?.machines || {} : null)
    } finally {
      setChecking(false)
    }
  }, [])
  const hasKey = Boolean(data?.key && !data.key.broken)
  useEffect(() => {
    if (data?.enabled && hasKey) check()
  }, [data?.enabled, hasKey, check])

  if (loading && !data) {
    return <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Loading…</div>
  }
  if (!data) return <p className="text-sm text-red-500" role="alert">{error || 'The Shell page could not be read.'}</p>

  const openShell = async (machine, password, previous) => {
    if (previous) await post('/key/relock', { password, previous })
    try {
      const got = await post('/open', { machine, password, cols: 100, rows: 30 })
      setAsking(null)
      setEnded(null)
      setOpen(got)
    } catch (err) {
      if (err.code === 'key_locked_with_previous') {
        setAsking({ machine, previous: true })
        return
      }
      if (err.status === 429) refetch()
      throw err
    }
  }
  const endShell = async () => {
    await post('/end').catch(() => null)
  }
  const resting = data.rest_seconds > 0
  // On a phone, while a shell is open, the page is the terminal (1.69.1): the rest comes back after it.
  const quiet = open ? 'max-md:hidden' : ''

  return (
    <div className="space-y-6">
      <div className={quiet}>
        <h1 className="flex items-center gap-2 text-xl font-semibold"><Terminal className="h-5 w-5" aria-hidden="true" />Shell</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
          A terminal on a machine, as that machine's admin account. Your Console password opens it, every time; each
          wrong one is emailed to staff. It ends when you close it or this page, after {data.idle_minutes} minutes with
          nothing typed, after {data.max_hours} hours, or when you sign out. The audit log notes who opened each shell
          and when; what is typed is never recorded.
        </p>
      </div>

      {!data.enabled && (
        <div className="rounded-lg border border-border bg-card p-4 text-sm">
          <p className="font-medium">The shell is off for this Console.</p>
          <p className="mt-1 text-muted-foreground">
            It is turned on in nomad.toml, under <span className="font-mono text-xs">[console.shell]</span>, with the
            machines it opens on and the admin account on each.
          </p>
        </div>
      )}
      {data.problems?.length > 0 && (
        <ul className={cn('space-y-1 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm', quiet)} aria-label="Problems in the settings">
          {data.problems.map((p) => <li key={p} className="flex gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" aria-hidden="true" />{p}</li>)}
        </ul>
      )}
      {data.enabled && !data.available && (
        <p className="text-sm text-red-500" role="alert">
          This Console lacks the cryptography package, which keeps the keys locked: install nomad-hpc[console] on the hub.
        </p>
      )}
      {data.enabled && !data.alerts_go_to_staff && (
        <p className={cn('text-sm text-amber-600 dark:text-amber-400', quiet)}>
          Wrong passwords have nowhere to be emailed: set <span className="font-mono text-xs">[support] email</span> or
          <span className="font-mono text-xs"> [console.shell] alert_to</span> in nomad.toml.
        </p>
      )}
      {resting && (
        <p className="rounded-md border border-red-500/40 bg-red-500/10 p-3 text-sm" role="alert">
          Too many wrong passwords: the Shell page rests for {Math.floor(data.rest_seconds / 60) + 1} more minutes.
        </p>
      )}

      {data.enabled && data.available && <div className={quiet}><KeyCard data={data} onChanged={refetch} /></div>}

      {data.enabled && data.machines.length > 0 && !open && (
        <section aria-labelledby="shell-machines" className="space-y-2">
          <div className="flex items-center gap-3">
            <h2 id="shell-machines" className="text-sm font-semibold">Machines</h2>
            {hasKey && (
              <button type="button" onClick={() => check(true)} disabled={checking}
                      className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:underline disabled:opacity-50">
                <RefreshCw className={cn('h-3 w-3', checking && 'animate-spin')} aria-hidden="true" />Ask again
              </button>
            )}
          </div>
          {data.session && (
            <p className="text-sm">
              You have a shell open on {data.session.machine} (in another page).{' '}
              <button type="button" onClick={() => endShell().then(refetch)} className="text-brand-500 hover:underline">End it</button>
            </p>
          )}
          <ul className="divide-y divide-border rounded-lg border border-border bg-card">
            {data.machines.map((m) => (
              <li key={m.name} className="space-y-2 p-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-medium">{m.name}</span>
                  <span className="font-mono text-xs text-muted-foreground">{m.at}{m.via ? ` via ${m.via}` : ''}</span>
                  {hasKey && <Badge answer={states?.[m.name]} checking={checking} />}
                  <button type="button" disabled={!hasKey || resting || Boolean(data.session) || asking?.machine === m.name}
                          onClick={() => setAsking({ machine: m.name, previous: false })}
                          className="ml-auto rounded-md bg-brand-500 px-3 py-1 text-xs font-medium text-white disabled:opacity-40">
                    Open a shell
                  </button>
                </div>
                {asking?.machine === m.name && (
                  <Ask title={`Your Console password opens a shell on ${m.name}, as ${m.account}.`}
                       action="Open" previous={asking.previous}
                       onSubmit={(pw, before) => openShell(m.name, pw, before)}
                       onCancel={() => setAsking(null)} />
                )}
              </li>
            ))}
          </ul>
          {ended && <p className="text-sm text-muted-foreground" role="status">{ended}</p>}
        </section>
      )}

      {open && (
        <div className="space-y-2">
          <ShellTerminal ticket={open.ticket} session={open.session} onEnd={endShell}
                         onEnded={(text) => setEnded(text || 'The shell ended.')} />
          {ended && (
            <div className="flex flex-wrap items-center gap-3 text-sm" role="status">
              <span className="text-muted-foreground">{ended}</span>
              <button type="button" onClick={() => { setOpen(null); refetch(); check(true) }}
                      className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">
                Back to the machines
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default ShellPage

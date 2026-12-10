// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Run a site's own command from a button (nomad 1.77.0), for one person or a
// batch: what will run, on which machine and as which account; the
// administrator's Console password, typed once for the whole batch (each run
// unlocks their Shell key with it for that one command); the commands' dry
// runs first when they have them; then each one, in turn, with what it wrote
// and what the check after it says. POST /api/admin/runs/request or /lab.
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, Circle, Loader2, SquareTerminal, XCircle } from 'lucide-react'
import { forgetAnswers } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { ACTION, ACTION_MANY, DOING, batchWords, filled, resultWords, stopsBatch, toneOf } from '@/lib/staffRuns'

const TONE = {
  ok: 'text-emerald-600 dark:text-emerald-400',
  done: 'text-muted-foreground',
  warn: 'text-amber-700 dark:text-amber-300',
  bad: 'text-destructive',
}

function Output({ r }) {
  return (
    <>
      <details open={r.items === 1 && !r.closed}>
        <summary className="cursor-pointer text-muted-foreground">
          What it wrote{r.rc !== null && r.rc !== undefined ? ` (exit ${r.rc})` : ''}
        </summary>
        <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded bg-background/70 px-2 py-1 font-mono text-[11px]">
          {r.output || '(nothing)'}
        </pre>
      </details>
      {r.check && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            The check after: <span className="font-mono">{r.check.command}</span>
            {r.check.ok === true ? ': it shows it' : r.check.ok === false ? ": it doesn't show it" : ': no answer'}
          </summary>
          <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-background/70 px-2 py-1 font-mono text-[11px]">
            {r.check.output || '(nothing)'}
          </pre>
        </details>
      )}
    </>
  )
}

// items: [{ key, label, kind, site, fields, path, body, who }], all of one kind.
export function RunPanel({ runs, items, onDone, onCancel }) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(null)           // 'preview' | 'do' while running
  const [results, setResults] = useState({})       // key -> answer, or { failed: text }
  const [error, setError] = useState(null)
  const stop = useRef(false)
  const kind = items[0]?.kind
  const many = items.length > 1
  const demo = Boolean(runs.demo)                  // nomad demo: nothing runs, no password asked
  const previews = items.every((i) => runs.sites[i.site]?.previews?.[kind])
  const ready = demo || Boolean(password)
  const run = async (step) => {
    setBusy(step)
    setError(null)
    stop.current = false
    const got = {}
    for (const i of items) {
      if (stop.current) break
      if (step === 'do' && results[i.key]?.closed) continue       // done already, on an earlier go
      got[i.key] = { running: true }
      setResults((was) => ({ ...was, [i.key]: { running: true } }))
      try {
        const res = await fetch(`/api/admin/runs/${i.path}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...i.body, step, password }) })
        const data = await res.json().catch(() => ({}))
        if (!res.ok) {
          const text = typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`
          if (stopsBatch(res.status)) {
            // The password, a rest, the Console: nothing else would run either.
            setResults((was) => { const next = { ...was }; delete next[i.key]; return next })
            setError(text)
            break
          }
          got[i.key] = { failed: text }
        } else {
          got[i.key] = { ...data, items: items.length }
        }
      } catch (e) {
        got[i.key] = { failed: e.message }
      }
      setResults((was) => ({ ...was, [i.key]: got[i.key] }))
    }
    setBusy(null)
    const closed = items.filter((i) => got[i.key]?.closed)
    if (closed.length) {
      forgetAnswers()
      if (items.every((i) => got[i.key]?.closed || results[i.key]?.closed)) setPassword('')
      await onDone?.(items.map((i) => ({ item: i, result: got[i.key] })).filter((x) => x.result))
    }
  }
  if (!runs.key || !runs.password) {
    return (
      <div className="mt-1 rounded-md border border-border bg-muted/30 p-2 space-y-1">
        <p className="text-muted-foreground">
          {!runs.password
            ? "This Console can't ask for your password again (you sign in with the campus sign-in), so it can't run commands for you."
            : <>These run with your own Shell key: set it up first on <Link to="/shell" className="text-brand-400 hover:underline">Admin, Shell</Link>.</>}
        </p>
        <button type="button" onClick={onCancel} className="text-muted-foreground hover:text-foreground">Close</button>
      </div>
    )
  }
  const sites = [...new Set(items.map((i) => i.site))]
  const allDone = items.every((i) => results[i.key]?.closed)
  const finished = items.filter((i) => results[i.key] && !results[i.key].running)
  return (
    <div className="mt-1 rounded-md border border-border bg-muted/30 p-2 space-y-2">
      <p className="flex flex-wrap items-center gap-1.5">
        <SquareTerminal className="h-3.5 w-3.5 text-brand-400" />
        <span>
          To {DOING[kind]}{many ? ` for ${items.length} people` : ''}, on {sites.map((site, n) => (
            <span key={site}>{n ? ', ' : ''}<span className="font-medium">{site}</span> as{' '}
              {demo ? 'its admin account' : <span className="font-mono">{runs.sites[site].at}</span>}
              {runs.sites[site].via && <> (through <span className="font-mono">{runs.sites[site].via}</span>)</>}
            </span>))}
          , {many ? 'these run, one after another:' : 'this runs:'}
        </span>
      </p>
      <ul className={cn('space-y-1', many && 'max-h-72 overflow-auto')}>
        {items.map((i) => {
          const r = results[i.key]
          const s = runs.sites[i.site]
          return (
            <li key={i.key} className="space-y-0.5">
              {many && (
                <p className="flex items-center gap-1.5">
                  {r?.running ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
                    : r?.closed ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                      : r?.failed || (r && toneOf(r) === 'bad') ? <XCircle className="h-3.5 w-3.5 text-destructive" />
                        : <Circle className="h-3.5 w-3.5 text-muted-foreground" />}
                  <span className="font-medium">{i.label}</span>
                </p>
              )}
              <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded bg-background/70 px-2 py-1 font-mono text-[11px]">
                {(s.folder ? `cd ${s.folder} && ` : '') + filled(s.commands[kind], i.fields)}
              </pre>
              {r?.failed && <p className="text-destructive">{r.failed}</p>}
              {r && !r.running && !r.failed && (
                <div className="space-y-1">
                  <p className={cn('font-medium', TONE[toneOf(r)])}>{resultWords(r, i.who)}</p>
                  <Output r={r} />
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {!allDone && (
        <div className="flex flex-wrap items-center gap-2">
          {demo ? (
            <span className="basis-full text-muted-foreground">The demo runs nothing: it says what would run, and where.</span>
          ) : (
            <input type="password" value={password} autoComplete="current-password" disabled={Boolean(busy)}
                   aria-label="Your Console password"
                   placeholder={many ? 'Your Console password, once for all' : 'Your Console password'}
                   onChange={(e) => setPassword(e.target.value)}
                   className="w-full max-w-[16rem] rounded-md border border-border bg-background px-2 py-0.5" />
          )}
          {previews && (
            <button type="button" disabled={Boolean(busy) || !ready} onClick={() => run('preview')}
                    className="rounded-md border border-border px-2.5 py-0.5 hover:bg-accent disabled:opacity-50">
              {many ? 'Show what they would do' : 'Show what it would do'}
            </button>
          )}
          <button type="button" disabled={Boolean(busy) || !ready} onClick={() => run('do')}
                  className="rounded-md bg-brand-600 px-2.5 py-0.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            {many ? `${ACTION_MANY[kind]} (${items.length})` : ACTION[kind]}
          </button>
          {busy && many && (
            <button type="button" onClick={() => { stop.current = true }}
                    className="rounded-md border border-border px-2.5 py-0.5 hover:bg-accent">Stop after this one</button>
          )}
          <button type="button" disabled={Boolean(busy)} onClick={onCancel}
                  className="text-muted-foreground hover:text-foreground">Cancel</button>
          {busy && <span className="inline-flex items-center gap-1 text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {busy === 'preview' ? 'Asking what it would do…' : 'Running…'}
            {many && ` ${finished.length} of ${items.length}`}
          </span>}
        </div>
      )}
      {error && <p className="text-destructive">{error}</p>}
      {many && finished.length > 0 && !busy && (
        <p className="text-muted-foreground">{batchWords(items.map((i) => results[i.key]).filter(Boolean))}</p>
      )}
      {allDone && (
        <button type="button" onClick={onCancel} className="text-muted-foreground hover:text-foreground">Close</button>
      )}
    </div>
  )
}

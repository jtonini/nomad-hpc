// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Copies (fix 139, nomad 1.58.0): your copies between machines, how far each
// is, what wasn't copied and why; Cancel one going, Start again one that
// stopped (it goes on from where it stopped). They run on the hub: closing
// the page doesn't stop them.
import { useCallback, useEffect, useRef, useState } from 'react'
import { CheckCircle2, Copy as CopyIcon, Loader2, RotateCcw, TriangleAlert, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { binaryNow } from '@/lib/units'
import { canStartAgain, copyState, copyTitle, leftOutWords, pollEvery } from '@/lib/copies'

const small = 'inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium border border-border hover:bg-accent disabled:opacity-50'

function Bar({ done, total }) {
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  return (
    <div className="h-1.5 w-full overflow-hidden rounded bg-muted" role="progressbar" aria-valuenow={pct}
         aria-valuemin={0} aria-valuemax={100} aria-label="How much of it is copied">
      <div className="h-full bg-brand-500 transition-all" style={{ width: `${pct}%` }} />
    </div>
  )
}

// nonce: a number the page changes when it has asked for a copy (read again at once).
// onConfirm({ how, why, retry }): Start again wants them to say it is them first.
export function FileCopies({ nonce, onConfirm, onCopied }) {
  const [copies, setCopies] = useState([])
  const [problem, setProblem] = useState(null)
  const [open, setOpen] = useState({})
  const timer = useRef(null)
  const wasGoing = useRef(new Set())

  const read = useCallback(async () => {
    try {
      const res = await fetch('/api/files/copies')
      const d = await res.json().catch(() => ({}))
      if (!res.ok || d.ok === false) { setProblem(typeof d.detail === 'string' ? d.detail : d.error || null); return [] }
      setProblem(null)
      const list = d.copies || []
      setCopies(list)
      // one that has just ended: the page reads its folder again (it may be the one shown)
      for (const c of list) if (!c.going && wasGoing.current.has(c.id)) onCopied?.(c)
      wasGoing.current = new Set(list.filter((c) => c.going).map((c) => c.id))
      return list
    } catch {
      return []
    }
  }, [onCopied])

  useEffect(() => {
    let live = true
    const loop = async () => {
      const got = await read()
      if (live) timer.current = setTimeout(loop, pollEvery(got))
    }
    loop()
    return () => { live = false; clearTimeout(timer.current) }
  }, [read, nonce])

  const act = async (c, what) => {
    try {
      const res = await fetch(`/api/files/copies/${c.id}/${what}`, { method: 'POST' })
      const d = await res.json().catch(() => ({}))
      if (res.status === 428 && d?.detail?.confirm) {
        onConfirm?.({ how: d.detail.confirm, why: String(d.detail.message || ''), retry: () => act(c, what) })
        return
      }
      if (!res.ok) setProblem(typeof d.detail === 'string' ? d.detail : `HTTP ${res.status}`)
    } finally {
      read()
    }
  }

  if (!copies.length && !problem) return null
  const binary = binaryNow()
  return (
    <section aria-label="Your copies between machines" className="rounded-lg border border-border px-4 py-2">
      <h2 className="flex items-center gap-2 pt-1 text-sm font-semibold">
        <CopyIcon className="h-4 w-4 text-muted-foreground" aria-hidden="true" />Copies
        <span className="text-xs font-normal text-muted-foreground">done by the Console as you; closing this page doesn&apos;t stop them</span>
      </h2>
      {problem && <p className="py-1 text-xs text-red-500">{problem}</p>}
      <ul className="divide-y divide-border">
        {copies.map((c) => {
          const bad = c.state === 'failed' || (c.state === 'done' && (c.files_failed || c.folders_failed))
          const Icon = c.going ? Loader2 : bad ? TriangleAlert : c.state === 'done' ? CheckCircle2 : X
          return (
            <li key={c.id} className="space-y-1.5 py-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Icon className={cn('h-4 w-4', c.going && c.state !== 'queued' && 'animate-spin',
                  bad ? 'text-amber-500' : c.state === 'done' ? 'text-emerald-500' : 'text-muted-foreground')} aria-hidden="true" />
                <span className="font-medium">{copyTitle(c)}</span>
                <span className="text-xs text-muted-foreground">from {c.from_site}</span>
                <span className="ml-auto flex gap-1.5">
                  {c.going && c.state !== 'cancelling' && (
                    <button type="button" className={small} onClick={() => act(c, 'cancel')}>
                      <X className="h-3 w-3" aria-hidden="true" />Cancel
                    </button>
                  )}
                  {canStartAgain(c) && (
                    <button type="button" className={small} onClick={() => act(c, 'again')}>
                      <RotateCcw className="h-3 w-3" aria-hidden="true" />Start again
                    </button>
                  )}
                </span>
              </div>
              <p className={cn('text-xs', c.state === 'failed' ? 'text-red-500' : 'text-muted-foreground')}>{copyState(c, binary)}</p>
              {c.state === 'copying' && c.bytes_total > 0 && <Bar done={c.bytes_done || 0} total={c.bytes_total} />}
              {leftOutWords(c.left_out) && <p className="text-xs text-muted-foreground">{leftOutWords(c.left_out)}</p>}
              {c.problems?.length > 0 && (
                <div>
                  <button type="button" className="text-xs text-brand-500 hover:underline" aria-expanded={!!open[c.id]}
                          onClick={() => setOpen((o) => ({ ...o, [c.id]: !o[c.id] }))}>
                    {open[c.id] ? 'Hide' : 'Show'} what wasn&apos;t copied
                  </button>
                  {open[c.id] && (
                    <ul className="mt-1 space-y-0.5 text-xs">
                      {c.problems.map((p) => (
                        <li key={`${p.rel}-${p.state}`}><span className="font-mono">{p.rel || '(it)'}</span>: {p.why}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export default FileCopies

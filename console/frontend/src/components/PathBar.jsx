// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The folder's path above a list of folders (My files, Copy to...): each part a
// link back up, and "Type a path" (1.81.1) for a place the clicks don't reach
// quickly, like /scratch or a folder on a lab machine. A typed path is from /,
// from ~ (their home there) or from the folder they are in; Tab finishes a
// folder's name as a shell does (TabComplete). It is read before going there,
// so a folder that isn't there, or isn't theirs to open, says so under the box
// and they stay where they are. The server checks it as it checks a clicked one.
import { useId, useRef, useState } from 'react'
import { Loader2, Pencil } from 'lucide-react'
import { cn } from '@/lib/utils'
import { crumbs, typedPath } from '@/lib/upload'
import { completePath } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

const small = 'inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium border border-border hover:bg-accent disabled:opacity-50'
const HINT = 'From /, from ~ (your home there), or from this folder. Tab finishes a folder’s name; Enter goes there, Esc stops.'

// path: the folder shown. home: theirs on that machine (for ~). label: what the
// path is, for screen readers. onGo(dir): go there. read(dir): the folder's
// listing as the server gives it ({ ok, dir, entries } or { ok: false, error }).
export function PathBar({ path, home, label, onGo, read, className }) {
  const [typing, setTyping] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const box = useRef(null)
  const saidId = useId()
  const tab = useTabComplete((t) => completePath(t, path, home, read), (v) => { setTyping(v); setError(null) })

  const stop = () => { setTyping(null); setError(null); setBusy(false); tab.clear() }
  const open = () => { setError(null); tab.clear(); setTyping(path || '/') }

  const submit = async (e) => {
    e.preventDefault()
    const target = typedPath(typing, path, home)
    if (!target) { setError('Type a folder’s path: from /, or ~ for your home.'); return }
    if (target === path) { stop(); return }
    setBusy(true)
    setError(null)
    tab.clear()
    let got
    try {
      got = await read(target)
    } catch (err) {
      got = { ok: false, error: err.message }
    }
    if (!got?.ok) { setError(`${target}: ${got?.error || 'it could not be read.'}`); setBusy(false); return }
    stop()
    onGo(got.dir || target)
  }

  if (typing !== null) {
    return (
      <form onSubmit={submit} className={cn('flex min-w-0 flex-1 flex-wrap items-center gap-2', className)}>
        <input ref={box} autoFocus value={typing} onChange={(e) => { setTyping(e.target.value); setError(null); tab.clear() }}
               onFocus={(e) => { if (e.target.value === (path || '/')) e.target.select() }}
               onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); stop() } else tab.onKeyDown(e) }}
               aria-label={`${label}: type its path`} aria-invalid={Boolean(error)} aria-describedby={saidId}
               placeholder="/scratch/you, or ~/data" spellCheck={false} autoCapitalize="off" autoCorrect="off" autoComplete="off"
               className="min-w-0 flex-1 basis-64 rounded-md border border-border bg-background px-2 py-1 font-mono text-sm" />
        <button type="submit" className={small} disabled={busy}>
          {busy && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}Go
        </button>
        <button type="button" className="text-xs text-muted-foreground hover:underline" onClick={stop}>Cancel</button>
        <p id={saidId} className={cn('w-full text-xs', error ? 'text-red-400' : 'text-muted-foreground')} role={error ? 'status' : undefined}>
          {error || HINT}
        </p>
        <TabChoices tab={tab} folders input={box} />
      </form>
    )
  }

  return (
    <div className={cn('flex min-w-0 flex-wrap items-center gap-1', className)}>
      <nav aria-label={label} className="flex flex-wrap items-center gap-0.5">
        {crumbs(path).map((c, i, all) => (
          <span key={c.path} className="flex items-center">
            {i > 1 && <span className="px-0.5 text-muted-foreground">/</span>}
            {i === all.length - 1 ? <span className="font-medium">{c.name}</span>
              : <button type="button" className="rounded px-1 text-brand-500 hover:underline" onClick={() => onGo(c.path)}>{c.name}</button>}
          </span>
        ))}
      </nav>
      <button type="button" className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
              disabled={!path} onClick={open}>
        <Pencil className="h-3 w-3" aria-hidden="true" />Type a path
      </button>
    </div>
  )
}

export default PathBar

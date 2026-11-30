// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Copy to... (fix 139, nomad 1.58.0): a file or a folder of yours copied to a
// folder of yours on another machine (or another folder here). Pick the
// machine, go to the folder, say what to do with a file there already, and
// the hub does the rest, as you on both, with your browser closed if you like.
import { useEffect, useState } from 'react'
import { ArrowUp, Copy as CopyIcon, Folder, Loader2, Monitor, Server, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { crumbs, joinPath, parentOf } from '@/lib/upload'
import { IF_THERE, nameOf } from '@/lib/copies'

const button = 'inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50'
const primary = cn(button, 'bg-brand-500 text-white hover:bg-brand-600')
const plain = cn(button, 'border border-border hover:bg-accent')
const small = 'inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium border border-border hover:bg-accent disabled:opacity-50'

const detail = (d, status) => (typeof d?.detail === 'string' ? d.detail : d?.detail?.message || `HTTP ${status}`)

async function getJson(url) {
  const res = await fetch(url)
  const d = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(detail(d, res.status))
  return d
}

// from: { site, path, kind: 'file' | 'folder' }. onAsked(copy): it is on its way.
// onConfirm({ how, why, retry }): the Console wants them to say it is them first.
export function CopyTo({ config, from, onAsked, onConfirm, onClose }) {
  const machines = config.clusters || []
  const [site, setSite] = useState(machines.find((m) => m.name !== from.site)?.name || from.site)
  const [start, setStart] = useState(null)
  const [dir, setDir] = useState('')
  const [listing, setListing] = useState(null)
  const [ifThere, setIfThere] = useState('skip')
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    setStart(null); setListing(null); setProblem(null)
    getJson(`/api/files/start?site=${encodeURIComponent(site)}`).then((got) => {
      if (!live) return
      if (got.ok === false) { setProblem(got.error); return }
      setStart(got)
      setDir(got.home)
    }).catch((e) => live && setProblem(e.message))
    return () => { live = false }
  }, [site])

  useEffect(() => {
    if (!dir) return undefined
    let live = true
    getJson(`/api/files/ls?site=${encodeURIComponent(site)}&dir=${encodeURIComponent(dir)}`).then((got) => {
      if (!live) return
      if (!got.ok) { setProblem(got.error || 'The folder could not be read.'); return }
      setProblem(null)
      setListing(got)
    }).catch((e) => live && setProblem(e.message))
    return () => { live = false }
  }, [site, dir])

  const here = listing?.dir || dir
  const sameFolder = site === from.site && parentOf(from.path) === here
  const intoItself = site === from.site && from.kind === 'folder'
    && (here === from.path || here.startsWith(`${from.path.replace(/\/+$/, '')}/`))

  const ask = async () => {
    setBusy(true)
    setProblem(null)
    try {
      const res = await fetch('/api/files/copy', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ from_site: from.site, from_path: from.path, kind: from.kind, to_site: site,
                               to_dir: here, if_there: ifThere }),
      })
      const d = await res.json().catch(() => ({}))
      if (res.status === 428 && d?.detail?.confirm) {
        onConfirm({ how: d.detail.confirm, why: String(d.detail.message || ''), retry: ask })
        return
      }
      if (!res.ok) throw new Error(detail(d, res.status))
      onAsked(d.copy)
    } catch (e) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }

  const folders = (listing?.entries || []).filter((x) => x.kind === 'folder' || x.kind === 'link')
  return (
    <div role="dialog" aria-label={`Copy ${nameOf(from.path)} to another machine`}
         className="space-y-3 rounded-lg border border-brand-500/40 bg-brand-500/5 p-4 text-sm">
      <div className="flex items-start gap-2">
        <CopyIcon className="mt-0.5 h-4 w-4 text-brand-500" aria-hidden="true" />
        <div className="flex-1">
          <p className="font-medium">Copy {from.kind === 'folder' ? 'the folder' : ''} {nameOf(from.path)} from {from.site}</p>
          <p className="text-xs text-muted-foreground">
            Choose the machine and the folder it goes in. The Console copies it as you, on both machines;
            you can close the page, and see how far it is under Copies.
          </p>
        </div>
        <button type="button" className={small} onClick={onClose} aria-label="Close"><X className="h-3 w-3" aria-hidden="true" /></button>
      </div>

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="The machine it goes to">
        {machines.map((m) => {
          const Icon = m.machine ? Monitor : Server
          return (
            <button key={m.name} type="button" aria-pressed={m.name === site} onClick={() => setSite(m.name)}
                    className={cn('inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm', m.name === site
                      ? 'border-brand-500/60 bg-brand-500/10 font-medium' : 'border-border text-muted-foreground hover:bg-accent')}>
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />{m.name}
              <span className="sr-only">{m.machine ? '(a lab machine)' : '(a cluster)'}</span>
            </button>
          )
        })}
      </div>

      {start?.folders?.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Your folders there">
          {start.folders.map((f) => (
            <button key={f} type="button" className={small} onClick={() => setDir(f)} aria-pressed={here === f}>
              <Folder className="h-3 w-3" aria-hidden="true" />{f === start.home ? 'Home' : f}
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <nav aria-label="The folder it goes in" className="flex flex-wrap items-center gap-0.5">
          {crumbs(here).map((c, i, all) => (
            <span key={c.path} className="flex items-center">
              {i > 1 && <span className="px-0.5 text-muted-foreground">/</span>}
              {i === all.length - 1 ? <span className="font-medium">{c.name}</span>
                : <button type="button" className="rounded px-1 text-brand-500 hover:underline" onClick={() => setDir(c.path)}>{c.name}</button>}
            </span>
          ))}
        </nav>
        <button type="button" className={cn(small, 'ml-auto')} disabled={!here || here === '/'} onClick={() => setDir(parentOf(here))}>
          <ArrowUp className="h-3 w-3" aria-hidden="true" />Up
        </button>
      </div>

      <div className="max-h-56 overflow-y-auto rounded-md border border-border">
        {!listing && !problem ? (
          <p className="flex items-center gap-2 px-3 py-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />Reading…</p>
        ) : folders.length === 0 ? (
          <p className="px-3 py-2 text-muted-foreground">No folders in here: it goes in this one.</p>
        ) : (
          <ul className="divide-y divide-border">
            {folders.map((x) => (
              <li key={x.name}>
                <button type="button" onClick={() => setDir(joinPath(here, x.name))}
                        className="flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-accent">
                  <Folder className="h-4 w-4 shrink-0 text-brand-500" aria-hidden="true" />{x.name}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <fieldset className="space-y-1">
        <legend className="text-xs font-medium text-muted-foreground">A file there already by the same name</legend>
        <div className="flex flex-wrap gap-3">
          {IF_THERE.map((o) => (
            <label key={o.id} className="inline-flex items-center gap-1.5">
              <input type="radio" name="if-there" value={o.id} checked={ifThere === o.id} onChange={() => setIfThere(o.id)} />
              {o.label}
            </label>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">{IF_THERE.find((o) => o.id === ifThere)?.said}
          {from.kind === 'folder' ? ' A folder there already by the same name is gone into (with Keep both, the copy gets a name of its own).' : ''}</p>
      </fieldset>

      {problem && <p className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2">{problem}</p>}
      {intoItself && <p className="text-amber-500">A folder can&apos;t be copied into itself: choose another folder.</p>}
      {sameFolder && ifThere !== 'keep' && <p className="text-amber-500">It is in this folder already: choose Keep both, or another folder.</p>}

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={primary} onClick={ask}
                disabled={busy || !listing || intoItself || (sameFolder && ifThere !== 'keep')}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <CopyIcon className="h-4 w-4" aria-hidden="true" />}
          Copy here
        </button>
        <span className="text-xs text-muted-foreground">to {site}: {here}</span>
        <button type="button" className={cn(plain, 'ml-auto')} onClick={onClose}>Cancel</button>
      </div>
      {config.copy_max_bytes > 0 && (
        <p className="text-xs text-muted-foreground">
          Up to {Math.round(config.copy_max_bytes / 1e9).toLocaleString('en-US')} GB and {Number(config.copy_files_max || 0).toLocaleString('en-US')} files
          and folders in one copy; for more, use rsync from one machine to the other.
        </p>
      )}
    </div>
  )
}

export default CopyTo

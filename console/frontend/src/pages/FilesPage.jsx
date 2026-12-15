// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// My files (fix 135, nomad 1.55.0): your files on a cluster, from the browser.
// Drop files on the page (or Choose files) and they go to the folder shown,
// as you, in pieces, each checked, the whole file checked before it is put in
// place -- never over a file there unless you say Replace. Download brings
// one back. A break costs nothing: drop the same file on the same folder
// again and it goes on from where it stopped. Bigger files, many files and
// whole folders: the rsync command for your own computer, shown here.
//
// Fix 139 (nomad 1.58.0): a whole folder dropped (or Choose a folder) goes
// too, its folders made first, a choice for a file there already made once
// for all of them if you like; Copy to... beside a file or a folder copies it
// to another machine (another cluster, a lab machine), done by the Console as
// you, closing the page or not (Copies shows how far each is); lab machines
// with the gate alone are among the machines, for their lab.
//
// Fix 140: a long folder scrolls inside its box, with Find in this folder;
// the machines are grouped (clusters, then each lab's machines), and staff
// are told they see every lab's, and which clusters aren't here and why.
// Fix 142: with [console.files] open = "labs", staff are told whom it is open
// to (staff and how many of the labs' people).
//
//   /files                       the first cluster it can reach, your home there
//   /files?site=&dir=            that folder there
import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  ArrowUp, CheckCircle2, Copy, CopyPlus, Download, File, Folder, FolderOpen, FolderPlus, FolderUp, Link2, Loader2,
  Monitor, RotateCcw, Server, Terminal, Upload, X,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { READ_ONLY, currentUser, viewingAs } from '@/lib/session'
import { noteActivity } from '@/lib/sessionKeeper'
import { Confirm } from '@/components/ScriptEditor'
import { aboutSize } from '@/lib/units'
import { useBinary } from '@/hooks/useUnits'
import {
  NAME_OK, cancelFile, crumbs, entriesOf, joinPath, otherName, parentOf, sendFile, sizeWords, stamp, timeLeft,
  treeFromPicked, walkEntries, whoReads, withName,
} from '@/lib/upload'
import { CopyTo } from '@/components/CopyTo'
import { FileCopies } from '@/components/FileCopies'

const button = 'inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50'
const primary = cn(button, 'bg-brand-500 text-white hover:bg-brand-600')
const plain = cn(button, 'border border-border hover:bg-accent')
const small = 'inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium border border-border hover:bg-accent disabled:opacity-50'
const GOING = ['waiting', 'checking', 'sending']
const MOST_DROPPED = 10000                                 // files and folders in one drop (more: rsync)
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

const detail = (d, status) => (typeof d?.detail === 'string' ? d.detail : d?.detail?.message || `HTTP ${status}`)

async function getJson(url) {
  const res = await fetch(url)
  const d = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(detail(d, res.status))
  return d
}

async function postJson(url, body, reads = false) {
  const res = await fetch(url, {
    method: 'POST', body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', ...(reads ? { 'X-Nomad-Reads': '1' } : {}) },
  })
  const d = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(detail(d, res.status))
  return d
}

function Note({ children, tone = 'amber' }) {
  const tones = { amber: 'border-amber-500/40 bg-amber-500/10', red: 'border-red-500/40 bg-red-500/10',
                  plain: 'border-border bg-muted/30' }
  return <div className={cn('rounded-md border px-3 py-2 text-sm', tones[tone])}>{children}</div>
}

function CommandLine({ label, text }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500) } catch { /* select it by hand */ }
  }
  return (
    <div className="space-y-1">
      <p className="text-xs text-muted-foreground">{label}</p>
      <div className="flex items-start gap-2">
        <code className="block flex-1 overflow-x-auto whitespace-pre rounded bg-muted/50 px-2 py-1.5 text-xs">{text}</code>
        <button type="button" onClick={copy} className={small} aria-label={`Copy: ${label}`}>
          <Copy className="h-3 w-3" aria-hidden="true" />{copied ? 'Copied' : 'Copy'}
        </button>
      </div>
    </div>
  )
}

// What to type on your own computer, for what the browser doesn't take.
function Commands({ commands, maxMb }) {
  if (!commands) return null
  return (
    <details className="rounded-md border border-border px-3 py-2">
      <summary className="flex cursor-pointer items-center gap-2 text-sm font-medium">
        <Terminal className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
        Bigger files (over {aboutSize(maxMb * 1024 * 1024)}), or a great many files: rsync from your computer
      </summary>
      <div className="mt-2 space-y-3 text-sm">
        <p className="text-xs text-muted-foreground">
          On your own computer, in a terminal (Mac: Terminal), in the folder where the file is.
          {' '}<code>FILE</code> is the file&apos;s name, <code>FOLDER</code> the folder&apos;s; run rsync again
          and it goes on from where it stopped. It asks for your password, as logging in does.
        </p>
        <CommandLine label="Put a file in this folder (Mac, Linux)" text={commands.put_rsync} />
        <CommandLine label="Put a whole folder in this folder" text={commands.put_folder_rsync} />
        <CommandLine label="On Windows (PowerShell)" text={commands.put_scp} />
      </div>
    </details>
  )
}

function Bar({ done, total }) {
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 100
  return (
    <div className="h-1.5 w-full overflow-hidden rounded bg-muted" role="progressbar" aria-valuenow={pct}
         aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full bg-brand-500 transition-all" style={{ width: `${pct}%` }} />
    </div>
  )
}

function QueueItem({ item, onReplace, onBoth, onSkip, onRetry, onCancel, onDrop, maxMb, commands, others = 0,
                    forAll = false, onForAll }) {
  const { state, name, done, total } = item
  const said = {
    waiting: 'Waiting', checking: `Checking what is there already (${sizeWords(done)})`,
    sending: `${sizeWords(done)} of ${sizeWords(total)}${item.left ? ` · ${item.left}` : ''}`,
    done: item.replaced ? 'Replaced' : 'There', exists: 'A file of that name is there already',
    failed: item.error, cancelled: 'Cancelled: nothing of it is left there', skipped: 'Not sent',
    paused: "Waiting for you to confirm it's you (above)",
    'too-big': `Over ${aboutSize(maxMb * 1024 * 1024)}: send it from your computer with rsync`,
  }[state]
  return (
    <li className="space-y-1.5 py-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {state === 'done' ? <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden="true" />
          : GOING.includes(state) ? <Loader2 className={cn('h-4 w-4', state !== 'waiting' && 'animate-spin')} aria-hidden="true" />
            : <File className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
        <span className="font-medium">{name}</span>
        <span className="text-xs text-muted-foreground">{sizeWords(total)} → {item.folder}</span>
        <span className={cn('text-xs', state === 'failed' ? 'text-red-500' : 'text-muted-foreground')}>{said}</span>
        <span className="ml-auto flex gap-1.5">
          {state === 'exists' && (
            <>
              <button type="button" className={small} onClick={onReplace}>Replace it</button>
              <button type="button" className={small} onClick={onBoth}>Keep both</button>
              <button type="button" className={small} onClick={onSkip}>Skip</button>
              {others > 0 && (
                <label className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                  <input type="checkbox" checked={forAll} onChange={(e) => onForAll(e.target.checked)} />
                  the same for the rest of this folder ({others.toLocaleString('en-US')} more)
                </label>
              )}
            </>
          )}
          {state === 'failed' && item.resumable && (
            <button type="button" className={small} onClick={onRetry}><RotateCcw className="h-3 w-3" aria-hidden="true" />Go on</button>
          )}
          {GOING.includes(state) && (
            <button type="button" className={small} onClick={onCancel}><X className="h-3 w-3" aria-hidden="true" />Cancel</button>
          )}
          {!GOING.includes(state) && state !== 'exists' && (
            <button type="button" className={small} onClick={onDrop} aria-label={`Remove ${name} from the list`}>
              <X className="h-3 w-3" aria-hidden="true" />
            </button>
          )}
        </span>
      </div>
      {(state === 'sending' || state === 'checking') && <Bar done={done} total={total} />}
      {state === 'done' && item.reads && <p className="text-xs text-muted-foreground">{whoReads(item.reads)}</p>}
      {state === 'too-big' && commands && (
        <CommandLine label="On your computer, in the folder where it is (Mac, Linux)" text={withName(commands.put_rsync, name)} />
      )}
    </li>
  )
}

export function FilesPage() {
  const [params, setParams] = useSearchParams()
  const me = currentUser()?.username || ''
  useBinary()                                              // sizes in the person's units (fix 136)
  const [config, setConfig] = useState(null)
  const [problem, setProblem] = useState(null)
  const site = params.get('site') || config?.clusters?.[0]?.name || ''
  const dir = params.get('dir') || ''
  const [start, setStart] = useState(null)
  const [listing, setListing] = useState(null)
  const [loading, setLoading] = useState(false)
  const [queue, setQueue] = useState([])
  const [confirm, setConfirm] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [said, setSaid] = useState(null)
  const [bigOne, setBigOne] = useState(null)
  const [naming, setNaming] = useState(null)
  const [find, setFind] = useState('')                     // Find in this folder (fix 140)
  const [copyFrom, setCopyFrom] = useState(null)          // { site, path, kind }: Copy to... open for it
  const [copyConfirm, setCopyConfirm] = useState(null)    // { how, why, retry }
  const [copiesNonce, setCopiesNonce] = useState(0)
  const [copyAsked, setCopyAsked] = useState(null)
  const [forAll, setForAll] = useState({})                 // a folder's batch -> the box ticked
  const policies = useRef({})                              // a folder's batch -> 'replace' | 'keep' | 'skip'
  const busy = useRef(false)
  const controllers = useRef({})
  const chooser = useRef(null)
  const folderChooser = useRef(null)
  const shown = useRef(null)                               // the folder shown now
  shown.current = listing?.dir

  useEffect(() => {
    getJson('/api/files/config').then(setConfig).catch((e) => setProblem(e.message))
  }, [])

  // where it opens: your home there
  useEffect(() => {
    if (!site || !config?.may) return
    let live = true
    setStart(null)
    getJson(`/api/files/start?site=${encodeURIComponent(site)}`).then((got) => {
      if (!live) return
      if (got.ok === false) { setProblem(got.error); return }
      setStart(got)
      if (!dir) setParams({ site, dir: got.home }, { replace: true })
    }).catch((e) => live && setProblem(e.message))
    return () => { live = false }
  }, [site, config?.may])                                  // eslint-disable-line react-hooks/exhaustive-deps

  const list = useCallback(async (d = dir) => {
    if (!site || !d) return
    setLoading(true)
    try {
      const got = await getJson(`/api/files/ls?site=${encodeURIComponent(site)}&dir=${encodeURIComponent(d)}`)
      if (!got.ok) { setProblem(got.error || 'The folder could not be read.'); setListing(null) } else { setProblem(null); setListing(got) }
    } catch (e) {
      setProblem(e.message)
    } finally {
      setLoading(false)
    }
  }, [site, dir])
  useEffect(() => { if (config?.may && dir) list(dir) }, [config?.may, site, dir])   // eslint-disable-line react-hooks/exhaustive-deps

  const go = (d) => { setSaid(null); setBigOne(null); setFind(''); setParams({ site, dir: d }) }
  const update = (id, change) => setQueue((q) => q.map((x) => (x.id === id ? { ...x, ...change } : x)))

  // files (each a File, or { file, rel } with its path from the folder shown) to send; batch: a folder's
  const add = (files, base = listing?.dir, batch = null) => {
    if (!files.length || !base) return
    const max = config.max_bytes
    const stampNow = Date.now()
    setQueue((q) => [...q, ...files.map((x, i) => {
      const file = x.file || x
      const rel = x.rel || file.name
      const path = joinPath(base, rel)
      const name = rel.split('/').pop()
      return {
        id: `${stampNow}-${i}-${rel}`, file, name, base: name, tried: [name], folder: parentOf(path), site, path,
        total: file.size, done: 0, replace: false, batch,
        state: !NAME_OK(name) ? 'failed' : file.size > max ? 'too-big' : 'waiting',
        error: !NAME_OK(name) ? "A name that can't go from here (a hidden file, or one with a slash): rename it first." : null,
      }
    })])
  }

  // a folder there, for a folder dropped: made, or one there already gone into
  const folderThere = async (path) => {
    try {
      const got = await postJson('/api/files/mkdir', { site, dir: path })
      if (got.ok || (got.exists && got.folder)) return null
      if (got.exists && got.folder === false) return `${path} is there already, and isn't a folder`
      // an older gate says only that it is there: a folder if it can be read as one
      const ls = await getJson(`/api/files/ls?site=${encodeURIComponent(site)}&dir=${encodeURIComponent(path)}`)
      return ls.ok ? null : (got.error || 'it could not be made')
    } catch (e) {
      return e.message
    }
  }

  // a folder dropped or chosen (fix 139): its folders made first, then its files sent, as one batch
  const addTree = async (tree) => {
    if (!listing) return
    const base = listing.dir
    const notes = []
    if (tree.hidden) notes.push(`${plural(tree.hidden, 'hidden file or folder', 'hidden files or folders')} left out`)
    if (tree.unreadable) notes.push(`${plural(tree.unreadable, 'file or folder', 'files or folders')} your browser couldn't read`)
    if (tree.more) notes.push(`only the first ${MOST_DROPPED.toLocaleString('en-US')} files and folders: for more, use the rsync command below`)
    const bad = []
    for (let i = 0; i < tree.folders.length; i += 1) {
      const rel = tree.folders[i]
      if (bad.some((b) => rel.startsWith(`${b.rel}/`))) continue
      setSaid(`Making the folders there: ${(i + 1).toLocaleString('en-US')} of ${tree.folders.length.toLocaleString('en-US')}…`)
      const why = await folderThere(joinPath(base, rel))
      if (why) bad.push({ rel, why })
    }
    if (bad.length) notes.push(`not sent, its folder couldn't be made: ${bad.slice(0, 3).map((b) => `${b.rel} (${b.why})`).join('; ')}${bad.length > 3 ? '…' : ''}`)
    const files = tree.files.filter((f) => !bad.some((b) => f.rel.startsWith(`${b.rel}/`)))
    setSaid(notes.length ? `${notes.join('. ')}.` : null)
    if (tree.folders.length && (listing?.dir === base)) list(base)
    add(files, base, `b${Date.now()}`)
  }

  // one file at a time, in the order dropped
  const process = useCallback(async (item) => {
    busy.current = true
    const controller = new AbortController()
    controllers.current[item.id] = controller
    let mark = { t: Date.now(), done: null }
    update(item.id, { state: 'checking' })
    const got = await sendFile({
      file: item.file, site: item.site, path: item.path, user: me, piece: config.piece, replace: item.replace,
      signal: controller.signal, onAlive: () => noteActivity(),
      onProgress: (p) => {
        const now = Date.now()
        if (p.phase === 'sending' && mark.done === null) mark = { t: now, done: p.done }
        const rate = mark.done !== null && now > mark.t + 3000 ? (p.done - mark.done) / (now - mark.t) : 0
        update(item.id, { state: p.phase, done: p.done, left: rate ? timeLeft(item.total - p.done, rate) : '' })
      },
    })
    delete controllers.current[item.id]
    busy.current = false
    if (got.done) {
      update(item.id, { state: 'done', done: item.total, reads: got.reads, replaced: got.replaced })
      if (item.folder === shown.current) list(item.folder)
    } else if (got.cancelled) {
      await cancelFile({ file: item.file, site: item.site, path: item.path, user: me })
      update(item.id, { state: 'cancelled' })
    } else if (got.exists) {
      const how = item.batch && policies.current[item.batch]
      if (how) choose(item, how)
      else update(item.id, { state: 'exists' })
    } else if (got.confirm) {
      update(item.id, { state: 'paused' })
      setConfirm({ how: got.confirm, why: got.error, id: item.id })
    } else {
      update(item.id, { state: 'failed', error: got.error, resumable: got.resumable !== false })
    }
  }, [config?.piece, me, list])                            // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (busy.current || confirm || !config) return
    const next = queue.find((x) => x.state === 'waiting')
    if (next) process(next)
  }, [queue, confirm, config, process])

  // leaving while a file goes: asked first (it can go on later, from where it stopped)
  useEffect(() => {
    const going = queue.some((x) => GOING.includes(x.state))
    if (!going) return undefined
    const stay = (e) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [queue])

  // never over a file it had started under the old name: what was sent of it, removed
  const forget = (item) => cancelFile({ file: item.file, site: item.site, path: item.path, user: me })
  // Replace it, Keep both or Skip, for one file there already (and, ticked, the rest of its folder's)
  const choose = (item, how) => {
    if (how === 'replace') { update(item.id, { state: 'waiting', replace: true }); return }
    forget(item)
    if (how === 'skip') { update(item.id, { state: 'skipped' }); return }
    setQueue((q) => {
      const taken = new Set([...(item.tried || []), ...q.filter((x) => x.folder === item.folder).map((x) => x.name),
        ...(item.folder === shown.current ? (listing?.entries || []).map((x) => x.name) : [])])
      const name = otherName(item.base || item.name, taken)
      return q.map((x) => (x.id === item.id ? { ...x, state: 'waiting', name, path: joinPath(item.folder, name),
                                                 tried: [...(x.tried || []), name] } : x))
    })
  }
  const chooseFor = (item, how) => {
    if (item.batch && forAll[item.batch]) {
      policies.current[item.batch] = how
      queue.filter((x) => x.batch === item.batch && x.state === 'exists').forEach((x) => choose(x, how))
      return
    }
    choose(item, how)
  }
  const cancel = (item) => {
    const c = controllers.current[item.id]
    if (c) { c.abort(); return }
    update(item.id, { state: 'cancelled' })
    forget(item)
  }
  const onDrop = async (e) => {
    e.preventDefault()
    setDragging(false)
    if (!listing) return
    const dropped = entriesOf(e.dataTransfer)              // now: the browser forgets them once the drop is over
    const tree = await walkEntries(dropped, MOST_DROPPED)
    if (tree.folders.length) { addTree(tree); return }
    setSaid(tree.hidden ? `${plural(tree.hidden, 'hidden file')} left out.` : null)
    add(tree.files)
  }

  const download = async (entry) => {
    setBigOne(null)
    try {
      const got = await postJson('/api/files/download', { site, path: joinPath(listing.dir, entry.name) }, true)
      if (got.too_big) { setBigOne({ name: entry.name, commands: got.commands }); return }
      if (!got.ok) { setProblem(got.error); return }
      const a = document.createElement('a')
      a.href = got.url
      a.download = got.name
      document.body.appendChild(a)
      a.click()
      a.remove()
    } catch (e) {
      setProblem(e.message)
    }
  }

  const makeFolder = async (e) => {
    e.preventDefault()
    const name = naming.trim()
    if (!NAME_OK(name)) { setProblem("A folder's name: no slash, not starting with a dot."); return }
    try {
      const got = await postJson('/api/files/mkdir', { site, dir: joinPath(listing.dir, name) })
      if (!got.ok) { setProblem(got.error); return }
      setNaming(null)
      go(got.dir)
    } catch (err) {
      setProblem(err.message)
    }
  }

  if (viewingAs()) return <div className="mx-auto mt-16 max-w-md"><Note>{READ_ONLY}</Note></div>
  if (!config) {
    return problem ? <div className="mx-auto mt-16 max-w-md"><Note>{problem}</Note></div>
      : <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Reading…</p>
  }
  if (config.available === false || !config.may) {
    return <div className="mx-auto mt-16 max-w-md"><Note>{config.why}</Note></div>
  }
  if (!config.clusters.length) {
    return <div className="mx-auto mt-16 max-w-md"><Note>No cluster lets files be moved from here yet.</Note></div>
  }
  const entries = listing?.entries || []
  const FIND_FROM = 25                                     // more entries than this: Find in this folder
  const needle = find.trim().toLowerCase()
  const found = needle ? entries.filter((x) => x.name.toLowerCase().includes(needle)) : entries
  const clusters = (config?.clusters || []).filter((c) => !c.machine)
  const labs = {}
  for (const c of config?.clusters || []) if (c.machine) (labs[c.lab || ''] ||= []).push(c)
  for (const k of Object.keys(labs)) labs[k].sort((a, b) => a.name.localeCompare(b.name))
  const chip = (c) => {
    const Icon = c.machine ? Monitor : Server
    return (
      <button key={c.name} type="button" aria-pressed={c.name === site}
              onClick={() => { setListing(null); setCopyFrom(null); setFind(''); setParams({ site: c.name }) }}
              className={cn('inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm', c.name === site
                ? 'border-brand-500/60 bg-brand-500/10 font-medium' : 'border-border text-muted-foreground hover:bg-accent')}>
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />{c.name}
        <span className="sr-only">{c.machine ? '(a lab machine)' : '(a cluster)'}</span>
      </button>
    )
  }
  const finished = queue.filter((x) => !GOING.includes(x.state) && !['exists', 'paused'].includes(x.state))
  // a file dropped anywhere on the page goes to the folder shown (never opened by the browser instead)
  return (
    <div className="mx-auto max-w-5xl space-y-5" onDrop={onDrop}
         onDragOver={(e) => { e.preventDefault(); if (listing) setDragging(true) }}
         onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragging(false) }}>
      <div className="flex flex-wrap items-center gap-3">
        <FolderOpen className="h-6 w-6 text-brand-500" aria-hidden="true" />
        <h1 className="text-2xl font-semibold tracking-tight">My files</h1>
      </div>
      {config.clusters.length > 1 && (
        <div className="space-y-1.5 rounded-lg border border-border px-3 py-2.5">
          {clusters.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Clusters">
              <span className="w-28 shrink-0 text-xs font-medium text-muted-foreground">Clusters</span>
              {clusters.map(chip)}
            </div>
          )}
          {Object.keys(labs).sort().map((lab) => (
            <div key={lab || '-'} className="flex flex-wrap items-center gap-1.5" role="group"
                 aria-label={lab ? `Lab machines of ${lab}` : 'Lab machines'}>
              <span className="w-28 shrink-0 text-xs font-medium text-muted-foreground" title={lab ? `The machines of ${lab}` : undefined}>
                Lab machines{lab ? <span className="block truncate font-normal">{lab}</span> : null}
              </span>
              {labs[lab].map(chip)}
            </div>
          ))}
          {config.staff && Object.keys(labs).length > 0 && (
            <p className="text-xs text-muted-foreground">
              You see every lab&apos;s machines because you are staff. Each lab&apos;s members see only their own lab&apos;s
              machines (the lab nomad knows each machine in), and no one else sees them. On any of them, files are read and
              written as the person, with their own permissions.
            </p>
          )}
          {config.staff && config.open_note && (
            <p className="text-xs text-muted-foreground">{config.open_note}</p>
          )}
          {config.staff && config.not_offered?.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Not here yet: {config.not_offered.map((x, i) => (
                <span key={x.name}>{i ? '; ' : ''}<span className="font-medium">{x.name}</span> ({x.why})</span>
              ))}.
            </p>
          )}
        </div>
      )}
      <p className="-mt-3 max-w-3xl text-sm text-muted-foreground">
        Your files on {site}: drop files or folders here to put them in the folder shown, download a file, or copy
        one to another machine. It is done as you, with your own permissions, and nothing is ever written over a file
        without asking.
      </p>

      {confirm && (
        <Confirm how={confirm.how} why={confirm.why} site={site} path={dir} action="Confirm and send"
                 back={`/files?site=${encodeURIComponent(site)}&dir=${encodeURIComponent(dir)}`}
                 backNote="You come back here: drop the files again and they go on from where they stopped."
                 onDone={() => { update(confirm.id, { state: 'waiting' }); setConfirm(null) }}
                 onCancel={() => { update(confirm.id, { state: 'skipped' }); setConfirm(null) }} />
      )}

      {start?.folders?.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5 text-sm" role="group" aria-label="Your folders">
          {start.folders.map((f) => (
            <button key={f} type="button" className={small} onClick={() => go(f)} aria-pressed={dir === f}>
              <Folder className="h-3 w-3" aria-hidden="true" />{f === start.home ? 'Home' : f}
            </button>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <nav aria-label="Folder" className="flex flex-wrap items-center gap-0.5 text-sm">
          {crumbs(listing?.dir || dir).map((c, i, all) => (
            <span key={c.path} className="flex items-center">
              {i > 1 && <span className="px-0.5 text-muted-foreground">/</span>}
              {i === all.length - 1 ? <span className="font-medium">{c.name}</span>
                : <button type="button" className="rounded px-1 text-brand-500 hover:underline" onClick={() => go(c.path)}>{c.name}</button>}
            </span>
          ))}
        </nav>
        <span className="ml-auto flex gap-1.5">
          <button type="button" className={plain} disabled={!listing || listing.dir === '/'} onClick={() => go(parentOf(listing.dir))}>
            <ArrowUp className="h-4 w-4" aria-hidden="true" />Up
          </button>
          <button type="button" className={plain} disabled={!listing} onClick={() => setNaming('')}>
            <FolderPlus className="h-4 w-4" aria-hidden="true" />New folder
          </button>
        </span>
      </div>
      {naming !== null && (
        <form onSubmit={makeFolder} className="flex flex-wrap items-center gap-2">
          <input autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} placeholder="The new folder's name"
                 aria-label="The new folder's name" className="w-64 rounded-md border border-border bg-background px-2 py-1 text-sm" />
          <button type="submit" className={primary} disabled={!naming.trim()}>Make it</button>
          <button type="button" className="text-xs text-muted-foreground hover:underline" onClick={() => setNaming(null)}>Cancel</button>
        </form>
      )}

      {problem && <Note tone="red">{problem}</Note>}

      <div className={cn('flex flex-col items-center gap-2 rounded-lg border-2 border-dashed px-4 py-6 text-center text-sm transition-colors',
             dragging ? 'border-brand-500 bg-brand-500/10' : 'border-border')}>
        <Upload className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
        <p>Drop files or folders here to put them in <span className="font-medium">{listing?.dir || dir}</span></p>
        <p className="text-xs text-muted-foreground">or</p>
        <span className="flex flex-wrap justify-center gap-2">
          <button type="button" className={primary} disabled={!listing} onClick={() => chooser.current?.click()}>Choose files</button>
          <button type="button" className={plain} disabled={!listing} onClick={() => folderChooser.current?.click()}>
            <FolderUp className="h-4 w-4" aria-hidden="true" />Choose a folder
          </button>
        </span>
        <input ref={chooser} type="file" multiple className="hidden" aria-hidden="true" tabIndex={-1}
               onChange={(e) => { add(Array.from(e.target.files || [])); e.target.value = '' }} />
        <input ref={folderChooser} type="file" multiple webkitdirectory="" directory="" className="hidden"
               aria-hidden="true" tabIndex={-1}
               onChange={(e) => { addTree(treeFromPicked(e.target.files, MOST_DROPPED)); e.target.value = '' }} />
        <p className="text-xs text-muted-foreground">Up to {aboutSize(config.max_bytes)} each. You can leave the page open and keep working elsewhere.</p>
      </div>
      {said && <Note tone="plain">{said}</Note>}

      {copyConfirm && (
        <Confirm how={copyConfirm.how} why={copyConfirm.why || "Confirm it's you to copy your files."} site={site} path={dir}
                 action="Confirm and copy"
                 back={`/files?site=${encodeURIComponent(site)}&dir=${encodeURIComponent(dir)}`}
                 backNote="You come back here: ask for the copy again."
                 onDone={() => { const again = copyConfirm.retry; setCopyConfirm(null); again?.() }}
                 onCancel={() => setCopyConfirm(null)} />
      )}
      {copyFrom && (
        <CopyTo config={config} from={copyFrom} onClose={() => setCopyFrom(null)}
                onConfirm={(c) => setCopyConfirm(c)}
                onAsked={(c) => { setCopyFrom(null); setCopyAsked(c); setCopiesNonce((n) => n + 1) }} />
      )}
      {copyAsked && (
        <Note tone="plain">
          On its way: {copyAsked.from_path.split('/').pop()} to {copyAsked.to_site}. The Console copies it as you; you can
          leave the page, and see how far it is under Copies.
          {' '}<button type="button" className="text-xs text-muted-foreground hover:underline" onClick={() => setCopyAsked(null)}>OK</button>
        </Note>
      )}

      {queue.length > 0 && (
        <section aria-label="Files being sent" className="rounded-lg border border-border px-4 py-2">
          <div className="flex items-center justify-between pt-1">
            <h2 className="text-sm font-semibold">Sending</h2>
            {finished.length > 0 && (
              <button type="button" className="text-xs text-muted-foreground hover:underline"
                      onClick={() => setQueue((q) => q.filter((x) => GOING.includes(x.state) || ['exists', 'paused'].includes(x.state)))}>
                Clear the finished ones
              </button>
            )}
          </div>
          <ul className="divide-y divide-border">
            {queue.map((item) => (
              <QueueItem key={item.id} item={item} maxMb={config.max_mb} commands={listing?.commands}
                         others={item.batch ? queue.filter((x) => x.batch === item.batch && x.id !== item.id
                           && !['done', 'skipped', 'cancelled', 'failed'].includes(x.state)).length : 0}
                         forAll={!!forAll[item.batch]}
                         onForAll={(on) => {
                           setForAll((f) => ({ ...f, [item.batch]: on }))
                           if (!on) delete policies.current[item.batch]
                         }}
                         onReplace={() => chooseFor(item, 'replace')}
                         onBoth={() => chooseFor(item, 'keep')}
                         onSkip={() => chooseFor(item, 'skip')}
                         onRetry={() => update(item.id, { state: 'waiting' })}
                         onCancel={() => cancel(item)}
                         onDrop={() => setQueue((q) => q.filter((x) => x.id !== item.id))} />
            ))}
          </ul>
        </section>
      )}

      <FileCopies nonce={copiesNonce} onConfirm={(c) => setCopyConfirm(c)}
                  onCopied={(c) => { if (c.to_site === site && c.to_dir === shown.current) list(shown.current) }} />

      {bigOne && (
        <div className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm">
          <p>{bigOne.name} is over {aboutSize(config.max_bytes)}: take it with rsync from your computer.</p>
          <CommandLine label={`On your computer, in the folder you want it in (Mac, Linux)`} text={bigOne.commands.get_rsync} />
          <CommandLine label="On Windows (PowerShell)" text={bigOne.commands.get_scp} />
        </div>
      )}

      {entries.length > FIND_FROM && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find in this folder"
                 aria-label="Find in this folder"
                 className="w-64 max-w-full rounded-md border border-border bg-background px-3 py-1.5 text-sm" />
          <span className="text-xs text-muted-foreground">
            {needle ? `${found.length.toLocaleString('en-US')} of ${entries.length.toLocaleString('en-US')}` : `${entries.length.toLocaleString('en-US')} items`}
            {listing?.more ? ' (the first ones only: use Find, or the rsync command below)' : ''}
          </span>
        </div>
      )}
      <section aria-label="What the folder holds" className="max-h-[32rem] overflow-auto rounded-lg border border-border">
        {loading && !listing ? (
          <p className="flex items-center gap-2 px-4 py-3 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Reading the folder…</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 bg-card text-left text-xs text-muted-foreground shadow-sm">
              <tr><th className="px-4 py-2 font-medium">Name</th><th className="px-2 py-2 font-medium">Size</th>
                <th className="hidden px-2 py-2 font-medium sm:table-cell">Changed</th><th className="px-4 py-2"><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {entries.length === 0 && (
                <tr><td colSpan={4} className="px-4 py-3 text-muted-foreground">Nothing here yet (hidden files aren&apos;t shown).</td></tr>
              )}
              {entries.length > 0 && found.length === 0 && (
                <tr><td colSpan={4} className="px-4 py-3 text-muted-foreground">Nothing here has &ldquo;{find.trim()}&rdquo; in its name.</td></tr>
              )}
              {found.map((x) => {
                const opens = x.kind === 'folder' || x.kind === 'link'
                const Icon = x.kind === 'folder' ? Folder : x.kind === 'link' ? Link2 : File
                return (
                  <tr key={x.name}>
                    <td className="px-4 py-1.5">
                      {opens ? (
                        <button type="button" onClick={() => go(joinPath(listing.dir, x.name))}
                                className="flex items-center gap-2 text-left text-brand-500 hover:underline">
                          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />{x.name}
                        </button>
                      ) : (
                        <span className="flex items-center gap-2"><Icon className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />{x.name}</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-muted-foreground">{x.kind === 'file' ? sizeWords(x.size) : ''}</td>
                    <td className="hidden whitespace-nowrap px-2 py-1.5 text-muted-foreground sm:table-cell">{stamp(x.mtime)}</td>
                    <td className="px-4 py-1.5 text-right">
                      <span className="inline-flex gap-1.5">
                        {(x.kind === 'file' || x.kind === 'link') && (
                          <button type="button" className={small} onClick={() => download(x)} aria-label={`Download ${x.name}`}>
                            <Download className="h-3 w-3" aria-hidden="true" /><span className="hidden sm:inline">Download</span>
                          </button>
                        )}
                        {config.copy && (x.kind === 'file' || x.kind === 'folder') && (
                          <button type="button" className={small} aria-label={`Copy ${x.name} to another machine`}
                                  onClick={() => { setCopyAsked(null); setCopyFrom({ site, path: joinPath(listing.dir, x.name), kind: x.kind }) }}>
                            <CopyPlus className="h-3 w-3" aria-hidden="true" /><span className="hidden sm:inline">Copy to…</span>
                          </button>
                        )}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
        {listing?.more && <p className="px-4 py-2 text-xs text-muted-foreground">Only the first 500 are shown.</p>}
      </section>

      <Commands commands={listing?.commands} maxMb={config.max_mb} />
    </div>
  )
}

export default FilesPage

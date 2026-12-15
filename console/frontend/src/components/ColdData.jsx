// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Data unchanged for a year (fix 109; nomad 1.44.0), on Diagnostics > Storage,
// for operators and administrators: who holds at least [console.cold_data]
// min_tb of it on a path, with their last job, labs and what the lab check
// said of them; each can become a case (REQ-0013) that moves from "to contact"
// to moved or kept, with notes. Asked for only when opened.
// GET /api/diagnostics/cold-data, /export.csv, /cases/{n}; POST /cases, /cases/{n}.
// Fix 138 (nomad 1.57.0): Write to them on each row, when they were written
// to, and who to write to again (written to 30 days ago, data still there).
import { useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { Archive, ChevronDown, Download, Loader2 } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { WriteToThem } from '@/components/ColdLetter'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'
import { againWords, writtenWords } from '@/lib/coldLetter'
import { agoWords, caseWords, dayOf, filtered, fullWords, keyOf, labsWords, nextStates, pct, tb,
  totalWords } from '@/lib/coldData'

const HELP = 'Everyone holding at least the set amount of data that hasn\'t changed in a year on one path, on every ' +
  'server nomad-storage.sh scans (copies apart). It is for talking with them about a better place for it: open a ' +
  'case from a row and move it on as the conversation goes. There is no alert for each person; a weekly email to ' +
  'Research Computing says what is new, and first any server nearly full. "Unchanged" is the scan\'s: the last ' +
  'change of each file (reading it doesn\'t count). nomad changes no file.'

async function post(path, body) {
  const res = await fetch(`/api/diagnostics/cold-data${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

async function download() {
  const res = await fetch('/api/diagnostics/cold-data/export.csv')
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '')?.[1] || 'data-unchanged.csv'
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const input = 'rounded-md border border-border bg-background px-2 py-0.5'

// One case: its notes, and the way to move it on or add a note.
function CaseBox({ c, states, said, onChanged }) {
  const { data, refetch } = useApi(`/diagnostics/cold-data/cases/${c.number}`)
  const [state, setState] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const viewing = Boolean(viewingAs())
  const needWhy = state === 'keep' && !note.trim()
  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      await post(`/cases/${c.number}`, { state: state || null, note: note || null })
      setState('')
      setNote('')
      forgetAnswers()
      await Promise.all([refetch(), onChanged()])
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const notes = data?.notes || []
  return (
    <div className="space-y-1.5">
      <p><span className="font-mono font-medium">{c.ref}</span> · {c.said}{c.reason ? `: ${c.reason}` : ''} · opened {dayOf(c.opened_at)} by <span className="font-mono">{c.opened_by}</span></p>
      {notes.length > 0 && (
        <ul className="space-y-0.5 text-muted-foreground">
          {notes.map((n, i) => (
            <li key={i}>
              {dayOf(n.at)} <span className="font-mono">{n.by}</span>: {n.state ? said[n.state] || n.state : 'note'}{n.note ? ` — ${n.note}` : ''}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex items-center gap-1">Now
          <select value={state} disabled={busy || viewing} onChange={(e) => setState(e.target.value)} className={input}>
            <option value="">{c.said} (no change)</option>
            {nextStates(states, c.state).map((s) => <option key={s} value={s}>{said[s] || s}</option>)}
          </select>
        </label>
        <input type="text" value={note} maxLength={600} disabled={busy || viewing} onChange={(e) => setNote(e.target.value)}
               aria-label="A note" placeholder={state === 'keep' ? 'Why it is kept (needed)' : 'A note: what was said, to whom'}
               className={cn(input, 'w-full max-w-sm')} />
        <button type="button" disabled={busy || viewing || needWhy || (!state && !note.trim())} onClick={save}
                title={viewing ? READ_ONLY : needWhy ? 'Say why it is kept' : undefined}
                className="rounded-md bg-brand-600 px-2.5 py-0.5 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
          Save
        </button>
        {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

function OpenBox({ r, onChanged, example }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const viewing = Boolean(viewingAs())
  const open = async () => {
    setBusy(true)
    setError(null)
    try {
      await post('/cases', { person: r.person, server: r.server, path: r.path, note: note || null })
      setNote('')
      forgetAnswers()
      await onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <input type="text" value={note} maxLength={600} disabled={busy || viewing} onChange={(e) => setNote(e.target.value)}
               aria-label="A note for the case" placeholder="A note (optional): who you'll write to"
               className={cn(input, 'w-full max-w-sm')} />
        <button type="button" disabled={busy || viewing} onClick={open} title={viewing ? READ_ONLY : undefined}
                className="rounded-md border border-border px-2.5 py-0.5 hover:bg-accent disabled:opacity-50">
          Open a case
        </button>
        {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>
      <p className="text-muted-foreground">It gets a number like {example}, from the account requests' sequence.</p>
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

function Row({ r, data, onChanged }) {
  const [open, setOpen] = useState(false)
  const c = r.case
  const again = againWords((data.again || {})[r.person])
  const written = writtenWords(r.last_letter)
  return (
    <li className="border-t border-border/50 py-1.5">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
              className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-0.5 text-left hover:bg-muted/30">
        <span className="font-mono font-medium sm:w-24">{r.person}</span>
        <span className="font-mono">{r.server}:{r.path}</span>
        <span className="tabular-nums">
          <span className="font-medium">{tb(r.unchanged_bytes)}</span>
          <span className="text-muted-foreground"> of {tb(r.bytes)} ({pct(r.share)})</span>
        </span>
        <span className={cn(c?.open ? 'text-amber-300' : c ? 'text-emerald-400' : 'text-muted-foreground')}>
          {c ? caseWords(c) : 'no case yet'}
        </span>
        <ChevronDown className={cn('ml-auto h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform',
          open && 'rotate-180')} />
      </button>
      <p className="text-muted-foreground">
        last change {agoWords(r.last_change) || 'not known'} · {r.last_job ? `last job ${agoWords(r.last_job)}` : 'no job'}
        {' · '}{labsWords(r.labs)}
        {r.lab_check && <> · <span className="text-foreground/80">lab check: {r.lab_check.said}</span> ({dayOf(r.lab_check.at)})</>}
        {written && <> · {written}</>}
        {again && <> · <span className="text-amber-300">{again}</span></>}
      </p>
      {open && (
        <div className="mt-1.5 space-y-2 pl-3">
          <p className="text-muted-foreground">
            {r.folders.length === 1 ? 'Folder' : 'Folders'}: <span className="font-mono">{r.folders.join(', ')}</span>
            {' · '}unchanged {r.unchanged_days} days or more · scanned {dayOf(r.scanned_at)}{r.complete ? '' : ' (not all of it)'}
            {r.on_list_since && ` · on the list since ${dayOf(r.on_list_since)}`}
          </p>
          {data.letters && (
            <div className="flex flex-wrap items-center gap-2">
              <WriteToThem person={r.person} onSent={onChanged} label={again ? 'Write to them again' : 'Write to them'} />
              <span className="text-muted-foreground">
                The email about all of theirs on the list, ready to read and change: to them, a copy to their
                faculty sponsor and to Research Computing.
              </span>
            </div>
          )}
          {c && <CaseBox c={c} states={data.states} said={data.said} onChanged={onChanged} />}
          {!c && <OpenBox r={r} onChanged={onChanged} example={data.example} />}
        </div>
      )}
    </li>
  )
}

function ColdList() {
  const w = useWords()
  const { data, error, loading, refetch } = useApi('/diagnostics/cold-data')
  const [show, setShow] = useState('all')
  const [server, setServer] = useState('')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(null)
  // Tab (1.81.1) finishes a person, a lab or a PI from the list.
  const findBox = useRef(null)
  const findTab = useTabComplete((t) => completeFrom((data?.rows || []).flatMap((r) => [r.person, r.case?.ref,
    ...(r.labs || []).flatMap((l) => [l.lab, l.name, ...(l.pis || [])])]), t), setText)
  if (error) return <p className="text-destructive">{error.replace(/^HTTP \d+: /, '')}</p>
  if (!data) return loading ? <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /> : null
  const rows = filtered(data.rows, { show, server, text, again: data.again })
  const toWrite = Object.keys(data.again || {}).length
  const servers = [...new Set(data.rows.map((r) => r.server))].sort()
  const get = async () => {
    setBusy(true)
    setFailed(null)
    try {
      await download()
    } catch (e) {
      setFailed(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2">
      {data.paths.filter((p) => p.nearly_full && p.listed_bytes > 0).map((p) => (
        <p key={`${p.server}:${p.path}`} className="font-medium text-amber-300">{fullWords(p)}</p>
      ))}
      <p>
        {data.people} {data.people === 1 ? 'person holds' : 'people hold'} {tb(data.total_bytes)} unchanged for{' '}
        {data.days} days or more, at least {data.min_tb} TB each on a path.
        <span className="text-muted-foreground"> As of {dayOf(data.as_of)}; the weekly email goes to {data.notify.join(', ') || 'no one yet ([console.cold_data] notify)'}.</span>
      </p>
      {(data.problems || []).map((p) => <p key={p} className="text-amber-300">{p}</p>)}
      <div className="flex flex-wrap items-center gap-2">
        <select value={show} onChange={(e) => setShow(e.target.value)} aria-label="Which" className={input}>
          <option value="all">Everyone on the list</option>
          <option value="none">No case yet</option>
          <option value="open">Open cases</option>
          <option value="closed">Moved or kept</option>
          {data.letters && <option value="again">To write to again ({toWrite})</option>}
        </select>
        {servers.length > 1 && (
          <select value={server} onChange={(e) => setServer(e.target.value)} aria-label="Server" className={input}>
            <option value="">every server</option>
            {servers.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        )}
        <input ref={findBox} type="search" value={text} onChange={(e) => { setText(e.target.value); findTab.clear() }}
               onKeyDown={findTab.onKeyDown} aria-label="Find (Tab finishes a name)"
               placeholder={`Find: a ${w.username}, a lab, a PI, ${data.example}`} className={cn(input, 'w-full max-w-xs')} />
        <span className="text-muted-foreground">{totalWords(rows)}</span>
        <TabChoices tab={findTab} input={findBox} />
      </div>
      {rows.length ? <ul>{rows.map((r) => <Row key={keyOf(r)} r={r} data={data} onChanged={refetch} />)}</ul>
        : <p className="text-muted-foreground">{data.rows.length ? 'None of them is shown by these choices.' : 'No one.'}</p>}
      {data.not_measured.length > 0 && (
        <p className="text-muted-foreground">Not measured: {data.not_measured.join('; ')}.</p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={busy} onClick={get}
                className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
          Download CSV
        </button>
        <span className="text-muted-foreground">It names people: for Research Computing. Each download is in the audit log.</span>
      </div>
      {failed && <p className="text-destructive">{failed}</p>}
    </div>
  )
}

export function ColdData() {
  const [shown, setShown] = useState(false)
  return (
    <section className="rounded-lg border border-border bg-card p-4 sm:p-5 text-xs space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Archive className="h-5 w-5 text-brand-500" />
        <h2 className="text-lg font-semibold">Data unchanged for a year</h2>
        <InfoTip label="What this is">{HELP}</InfoTip>
        <button type="button" onClick={() => setShown(!shown)} aria-expanded={shown}
                className="ml-auto inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-accent">
          {shown ? 'Hide the list' : 'Show the list'}
          <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', shown && 'rotate-180')} />
        </button>
      </div>
      {!shown && <p className="text-muted-foreground">Who holds it, and the conversations about a better place for it.</p>}
      {shown && <ColdList />}
    </section>
  )
}

// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Account requests (fix 102; nomad 1.42.0): on a lab's card on My lab, its PI
// asks Research Computing for accounts for their students. They type or paste
// NetIDs, addresses or names, or give a table, and pick the clusters; nomad
// says who each one is (the campus directory) and who has an account already,
// before anything is sent. Research Computing makes the accounts and the PI is
// emailed as each is made. The lab's requests are listed, with what became of
// each. GET /api/v1/lab/accounts?group=, POST /check, /request, /withdraw.
// People who ask for their own account (nomad 1.76.0) are listed for the PI
// to approve, or not with a note: approved, it is the PI's request
// (POST /ask/decide), with the number the person's ask took.
import { useEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { CheckCircle2, Hand, Loader2, UserPlus } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { READ_ONLY, viewingAs } from '@/lib/session'
import { whenOf } from '@/lib/labCheck'
import { FILE_TYPES, MOST_BYTES, STATE_LABELS, askWho, coveredOn, firstPicks, hintsOf, needsLook, picked, refOf,
  statusOf, stillToMake, summaryOf, toBase64 } from '@/lib/labAccounts'

const HELP = 'Ask Research Computing for accounts for the people in your lab. nomad looks each one up in the ' +
  'campus directory first, so you can see it is the right person, and says who has an account already. ' +
  'Research Computing makes the accounts and you are emailed as each one is ready. Every request is kept here, ' +
  'with what became of it.'
const placeholder = (username) => `One per line: a ${username} (jdoe), an email address, or a name (Jane Doe, or Doe, Jane)`

async function post(path, body) {
  const res = await fetch(`/api/v1/lab/accounts/${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

function Hints({ person, sites }) {
  const hints = hintsOf(person)
  if (!hints.length) return null
  const all = sites.length > 0 && coveredOn(person, sites).length === sites.length
  return <span className={cn('text-[11px]', all ? 'text-amber-300' : 'text-muted-foreground')}> · {hints.join('; ')}</span>
}

// One line of the check: found (a box to send them), several (pick one), or why not.
function Line({ r, i, pick, setPick, sites, busy }) {
  const name = `pick-${i}`
  if (r.status === 'found') {
    return (
      <li className="flex gap-2 border-t border-border/50 py-1">
        <span className="w-5 shrink-0">
          <input type="checkbox" id={name} checked={pick === r.netid} disabled={busy}
                 onChange={(e) => setPick(i, e.target.checked ? r.netid : null)} />
        </span>
        <span className="min-w-0 break-words">
          <label htmlFor={name}>
            <span className="font-medium">{r.name}</span> <span className="font-mono text-muted-foreground">{r.netid}</span>
            <Hints person={r} sites={sites} />
            {r.text.toLowerCase() !== r.netid && <span className="text-[11px] text-muted-foreground"> · from “{r.text}”</span>}
          </label>
        </span>
      </li>
    )
  }
  if (r.status === 'choose') {
    return (
      <li className="flex gap-2 border-t border-border/50 py-1">
        <span className="w-5 shrink-0" />
        <fieldset className="min-w-0 break-words">
            <legend className="text-amber-300">“{r.text}”: {statusOf(r)}</legend>
            {r.choices.map((c) => (
              <label key={c.netid} className="flex items-baseline gap-1.5">
                <input type="radio" name={name} checked={pick === c.netid} disabled={busy}
                       onChange={() => setPick(i, c.netid)} />
                <span>{c.name}</span> <span className="font-mono text-muted-foreground">{c.netid}</span>
                <Hints person={c} sites={sites} />
              </label>
            ))}
            <label className="flex items-baseline gap-1.5 text-muted-foreground">
              <input type="radio" name={name} checked={!pick} disabled={busy} onChange={() => setPick(i, null)} />
              None of them
            </label>
        </fieldset>
      </li>
    )
  }
  return (
    <li className="flex gap-2 border-t border-border/50 py-1">
      <span className="w-5 shrink-0 text-muted-foreground" aria-hidden>–</span>
      <span className="min-w-0 break-words"><span className="font-mono">{r.text}</span>: <span className="text-amber-300">{statusOf(r)}</span></span>
    </li>
  )
}

function Ask({ group, sites, most, onSent, onCancel }) {
  const w = useWords()
  const [chosen, setChosen] = useState(sites.length === 1 ? [...sites] : [])
  const [text, setText] = useState('')
  const [file, setFile] = useState(null)              // { name, data }
  const [rows, setRows] = useState(null)
  const [picks, setPicks] = useState({})
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const fileInput = useRef(null)
  // A cluster picked or unpicked after the check: who is picked to start with follows.
  useEffect(() => {
    if (!rows) return
    const first = firstPicks(rows, chosen)
    setPicks((was) => Object.fromEntries(rows.map((r, i) => [i, r.status === 'found' ? first[i] : (was[i] ?? null)])))
  }, [chosen]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (s) => setChosen((was) => (was.includes(s) ? was.filter((x) => x !== s) : [...was, s].sort()))
  const read = async (f) => {
    setError(null)
    if (!f) { setFile(null); return }
    if (f.size > MOST_BYTES) { setError('The file is larger than 2 MB.'); return }
    setFile({ name: f.name, data: toBase64(await f.arrayBuffer()) })
    setRows(null)
  }
  const check = async () => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('check', { group, text, file })
      setRows(got.rows)
      setPicks(firstPicks(got.rows, chosen))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const people = rows ? picked(rows, picks) : []
  const send = async () => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('request', { group, sites: chosen, netids: people.map((p) => p.netid), note: note || null })
      forgetAnswers()
      onSent(got.request)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const look = rows ? needsLook(rows, picks) : 0
  return (
    <div className="rounded-md border border-border bg-background/40 px-2.5 py-2 space-y-2">
      <fieldset className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <legend className="mr-1 inline font-medium">On</legend>
        {sites.map((s) => (
          <label key={s} className="inline-flex items-center gap-1">
            <input type="checkbox" checked={chosen.includes(s)} disabled={busy} onChange={() => toggle(s)} /> {s}
          </label>
        ))}
      </fieldset>
      <div className="space-y-1">
        <label htmlFor={`people-${group}`} className="font-medium">Who</label>
        <textarea id={`people-${group}`} rows={4} value={text} disabled={busy} placeholder={placeholder(w.username)}
                  onChange={(e) => { setText(e.target.value); setRows(null) }}
                  className="w-full rounded-md border border-border bg-background px-2 py-1 font-mono text-[11px]" />
        <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
          <span>or a table:</span>
          <input ref={fileInput} type="file" accept={FILE_TYPES} disabled={busy} aria-label="A table of people"
                 onChange={(e) => read(e.target.files?.[0])}
                 className="text-[11px] file:mr-2 file:rounded-md file:border file:border-border file:bg-background file:px-2 file:py-0.5 file:text-foreground" />
          {file && (
            <button type="button" className="hover:text-foreground" disabled={busy}
                    onClick={() => { setFile(null); setRows(null); if (fileInput.current) fileInput.current.value = '' }}>
              remove
            </button>
          )}
          <InfoTip label="What a table may be">
            CSV, tab-separated or Excel (.xlsx), with a header row naming its columns: Username (or NetID, Login), Email,
            First name, Last name or Name. Without a header, each row is read like a line typed here.
          </InfoTip>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={busy || (!text.trim() && !file)} onClick={check}
                className="rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
          Look them up
        </button>
        <button type="button" disabled={busy} onClick={onCancel} className="text-muted-foreground hover:text-foreground">Cancel</button>
        {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>
      {rows && (
        <div className="space-y-2">
          <ul>
            {rows.map((r, i) => (
              <Line key={`${i}|${r.text}`} r={r} i={i} pick={picks[i]} sites={chosen} busy={busy}
                    setPick={(k, v) => setPicks((was) => ({ ...was, [k]: v }))} />
            ))}
          </ul>
          {look > 0 && (
            <p className="text-muted-foreground">
              {look === 1 ? 'One line is' : `${look} lines are`} not sent as {look === 1 ? 'it is' : 'they are'}: fix
              {look === 1 ? ' it' : ' them'} above and look them up again, or send the others.
            </p>
          )}
          <input type="text" value={note} maxLength={600} disabled={busy} aria-label="A note for Research Computing"
                 placeholder="A note for Research Computing (optional): what they will work on, until when"
                 onChange={(e) => setNote(e.target.value)}
                 className="w-full rounded-md border border-border bg-background px-2 py-0.5" />
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" disabled={busy || !people.length || !chosen.length || people.length > most} onClick={send}
                    title={!chosen.length ? 'Pick the clusters first' : people.length > most ? `${most} at most` : undefined}
                    className="rounded-md bg-brand-600 px-2.5 py-1 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
              Ask Research Computing for {people.length === 1 ? 'this account' : `${people.length} people's accounts`}
            </button>
            {!chosen.length && <span className="text-amber-300">Pick the clusters first.</span>}
          </div>
        </div>
      )}
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

function Request({ req, may, onWithdrawn }) {
  const [open, setOpen] = useState(req.open > 0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const withdraw = async (p) => {
    setBusy(true)
    setError(null)
    try {
      await post('withdraw', { request: req.id, netid: p.netid, site: p.site })
      forgetAnswers()
      onWithdrawn()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="border-t border-border/50 py-1">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="text-left hover:underline">
        <span className="font-mono">{refOf(req)}</span> · {whenOf(req.at)} · {summaryOf(req)}
      </button>
      {open && (
        <div className="mt-1 space-y-1 pl-3">
          {req.note && <p className="text-muted-foreground">{req.their_own ? 'Note' : 'Your note'}: {req.note}</p>}
          <ul>
            {req.people.map((p) => (
              <li key={`${p.netid}|${p.site}`} className="flex flex-wrap gap-x-3 py-0.5">
                <span className="font-mono sm:w-24">{p.netid}</span>
                <span className="sm:w-44">{p.name}</span>
                <span className="sm:w-20">{p.site}</span>
                <span className={cn(p.state === 'made' ? 'text-emerald-400' : p.state === 'not_made' ? 'text-amber-300'
                  : 'text-muted-foreground')}>
                  {STATE_LABELS[p.state] || p.state}
                  {p.closed_at && ` ${whenOf(p.closed_at)}`}
                  {p.closed_note && `: ${p.closed_note}`}
                  {p.state === 'asked' && may && (
                    <button type="button" disabled={busy} onClick={() => withdraw(p)}
                            className="ml-2 text-brand-400 hover:underline disabled:opacity-50">withdraw</button>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {error && <p className="text-destructive">{error}</p>}
        </div>
      )}
    </li>
  )
}

// A person's own ask, waiting for the PI (nomad 1.76.0): approve it (it goes to
// Research Computing as the PI's request), or not, with a note they read.
function Waiting({ a, may, onDone }) {
  const [no, setNo] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const decide = async (approve) => {
    setBusy(true)
    setError(null)
    try {
      const got = await post('ask/decide', { ask: a.id, approve, note: note.trim() || null })
      forgetAnswers()
      onDone(got)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <li className="border-t border-border/50 py-1.5 space-y-1">
      <p className="break-words">
        <span className="font-medium">{askWho(a)}</span>
        <span className="text-muted-foreground"> · on {(a.sites || []).join(', ')} · asked {whenOf(a.at)} · <span className="font-mono">{refOf(a)}</span></span>
      </p>
      {a.note && <p className="text-muted-foreground break-words">Their note: {a.note}</p>}
      {a.has?.length > 0 && <p className="text-amber-300">nomad sees an account of theirs on {a.has.join(', ')} already.</p>}
      {may && !no && (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" disabled={busy} onClick={() => decide(true)}
                  className="rounded-md bg-brand-600 px-2.5 py-1 font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            Approve
          </button>
          <button type="button" disabled={busy} onClick={() => setNo(true)}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
            Don't approve…
          </button>
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
        </div>
      )}
      {may && no && (
        <div className="space-y-1">
          <input type="text" value={note} maxLength={600} disabled={busy} autoFocus
                 aria-label={`Why not, for ${a.name || a.netid}`}
                 placeholder={`Why not: ${a.name || a.netid} reads this`}
                 onChange={(e) => setNote(e.target.value)}
                 className="w-full rounded-md border border-border bg-background px-2 py-0.5" />
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" disabled={busy || !note.trim()} onClick={() => decide(false)}
                    className="rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
              Don't approve it
            </button>
            <button type="button" disabled={busy} onClick={() => { setNo(false); setNote('') }}
                    className="text-muted-foreground hover:text-foreground">Cancel</button>
          </div>
        </div>
      )}
      {error && <p className="text-destructive">{error}</p>}
    </li>
  )
}

const ASK_DONE = { approved: 'approved', declined: 'not approved', withdrawn: 'withdrawn by them' }

function AskedByThem({ asks, may, onChanged }) {
  const [said, setSaid] = useState(null)
  const waiting = asks.filter((a) => a.state === 'waiting')
  const done = asks.filter((a) => a.state !== 'waiting').slice(0, 10)
  const [open, setOpen] = useState(false)
  if (!asks.length && !said) return null
  return (
    <div className="space-y-1">
      <p className="inline-flex items-center gap-1.5 font-medium">
        <Hand className="h-3.5 w-3.5 text-brand-400" />
        Asked for by people themselves
        <InfoTip label="Who these are">
          People who asked for their own account, naming your lab. Nothing goes to Research Computing until you
          approve it; then it is your request, with the same number. If you don't approve it, they read your note.
        </InfoTip>
      </p>
      {said && (
        <p className={cn(said.status === 'approved' ? 'text-emerald-400' : 'text-muted-foreground')}>
          {said.status === 'approved'
            ? `Approved: sent to Research Computing as ${refOf(said.request)}. You and ${said.ask.name || said.ask.netid} will be emailed when it is made.`
            : `Not approved: ${said.ask.name || said.ask.netid} is told, with your note.`}
          {said.email_person === 'demo' && ' (The demo sends no email.)'}
        </p>
      )}
      {waiting.length > 0 && (
        <ul>{waiting.map((a) => <Waiting key={a.id} a={a} may={may} onDone={(got) => { setSaid(got); onChanged() }} />)}</ul>
      )}
      {!waiting.length && !said && <p className="text-muted-foreground">None waiting for you.</p>}
      {done.length > 0 && (
        <div>
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
                  className="text-muted-foreground hover:text-foreground hover:underline">
            {open ? 'Hide' : 'Show'} the ones decided ({done.length})
          </button>
          {open && (
            <ul className="mt-1">
              {done.map((a) => (
                <li key={a.id} className="py-0.5 text-muted-foreground break-words">
                  <span className="font-mono">{refOf(a)}</span> · {askWho(a)} · {ASK_DONE[a.state] || a.state}
                  {a.decided_at && ` ${whenOf(a.decided_at)}`}{a.decided_note && `: ${a.decided_note}`}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

export function LabAccountsCard({ v, sites, most, onChanged }) {
  const [asking, setAsking] = useState(false)
  const [sent, setSent] = useState(null)
  const viewing = Boolean(viewingAs())
  const may = Boolean(v.may_ask) && !viewing
  // Under View as, the card as its PI sees it, read only (fix 107): it used to
  // vanish when the lab had no requests yet, so the one looking saw nothing.
  const shown = Boolean(v.leads) && viewing
  const open = v.requests.reduce((n, r) => n + r.open, 0)
  const asks = v.asks || []
  const waiting = asks.filter((a) => a.state === 'waiting').length
  if (!may && !shown && !v.requests.length && !asks.length) return null
  return (
    <div className="rounded-md border border-border px-3 py-2.5 text-xs space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-sm font-medium">
          <UserPlus className="h-4 w-4 text-brand-400" />
          Request accounts
          <InfoTip label="How it works">{HELP}</InfoTip>
        </span>
        <span className="flex flex-wrap gap-x-3">
          {waiting > 0 && <span className="text-amber-300">{waiting} waiting for you</span>}
          {open > 0 && <span className="text-muted-foreground">{stillToMake(open)}</span>}
        </span>
      </div>
      <AskedByThem asks={asks} may={may} onChanged={onChanged} />
      {sent && (
        <p className="text-emerald-400">
          <CheckCircle2 className="mr-1 inline h-3.5 w-3.5 align-[-2px]" />Sent as request {refOf(sent)}. You will be emailed as each account is made.
          {sent.email !== 'sent' && (
            <span className="text-amber-300"> (The email to Research Computing wasn't sent; they see the request in the Console.)</span>
          )}
          {sent.skipped?.length > 0 && (
            <span className="text-muted-foreground"> Already asked for, so not asked again: {sent.skipped.map((x) => `${x.netid} on ${x.site}`).join(', ')}.</span>
          )}
        </p>
      )}
      {may && !asking && (
        <button type="button" onClick={() => { setAsking(true); setSent(null) }}
                className="rounded-md border border-border px-2.5 py-1 hover:bg-accent">
          Ask for accounts…
        </button>
      )}
      {shown && (
        <button type="button" disabled title={READ_ONLY}
                className="rounded-md border border-border px-2.5 py-1 opacity-50 cursor-not-allowed">
          Ask for accounts…
        </button>
      )}
      {!may && viewing && <p className="text-muted-foreground">{READ_ONLY}</p>}
      {may && asking && (
        <Ask group={v.lab} sites={sites} most={most} onCancel={() => setAsking(false)}
             onSent={(req) => { setAsking(false); setSent(req); onChanged() }} />
      )}
      {v.requests.length > 0 && (
        <ul>
          {v.requests.map((r) => <Request key={r.id} req={r} may={may} onWithdrawn={onChanged} />)}
        </ul>
      )}
    </div>
  )
}

// On a lab's card on My lab: its requests, and the PI's way to ask. Nothing
// at all when account requests are off (an older nomad included), or for
// someone who neither leads the lab nor sees its requests.
export function LabAccounts({ group }) {
  const { data, refetch } = useApi(group ? `/v1/lab/accounts?group=${encodeURIComponent(group)}` : null)
  const v = data?.labs?.[0]
  if (!data?.on || !v) return null
  return <LabAccountsCard v={v} sites={data.sites || []} most={data.most || 100} onChanged={refetch} />
}

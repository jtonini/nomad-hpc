// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Ask for help (fix 134, nomad 1.54.0): a request to the computing center with
// a number (REQ-0042), the person's own context, read in full before it goes,
// and the conversation kept. The center's name is the site's ([support] team
// in nomad.toml): "Ask HPC" at one place, "Ask Research Computing" by default.
//
//   /help                      ask; your requests; staff: everyone's
//   /help?job=&site=&submit=   about that job (its page links here)
//   /help?from=/some/page      the page you came from goes with it, if you keep it
//   /help?request=42           that request, open
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CheckCircle2, Inbox, LifeBuoy, Loader2, MessageSquare, Send } from 'lucide-react'
import { useApi, forgetAnswers } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { READ_ONLY, currentUser, isAdmin, isStaff, viewingAs } from '@/lib/session'
import {
  ABOUT, MESSAGE_MAX, PART_HELP, SUBJECT_MAX, askLabel, contextQuery, day, emailNote, fromQuery, lastWords,
  problem, sideWords, stateWords, teamOf,
} from '@/lib/askHelp'

const field = 'w-full rounded-md border border-border bg-background px-3 py-2 text-sm'
const button = 'inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50'
const primary = cn(button, 'bg-brand-500 text-white hover:bg-brand-600')
const plain = cn(button, 'border border-border hover:bg-accent')

async function send(url, body) {
  const res = await fetch(`/api${url}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const got = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(typeof got.detail === 'string' ? got.detail : `Not accepted (HTTP ${res.status}).`)
  }
  forgetAnswers()
  return got
}

function Problem({ children }) {
  return <p role="alert" className="rounded-md border border-red-500/40 bg-red-500/5 px-3 py-2 text-sm text-red-700 dark:text-red-300">{children}</p>
}

function Note({ children }) {
  return <p className="rounded-md border border-amber-500/40 bg-amber-500/5 px-3 py-2 text-sm text-amber-800 dark:text-amber-200">{children}</p>
}

// --- asking -------------------------------------------------------------------------------

function jobKey(j) { return `${j.site ?? ''}|${j.job_id}|${j.submit_time ?? ''}` }

function JobPicker({ value, onChange, start }) {
  const { data, loading } = useApi('/home')
  const jobs = useMemo(() => {
    const all = [...(data?.now || []), ...(data?.finished || [])]
    if (start?.job && !all.some((j) => String(j.job_id) === start.job && (j.site ?? '') === (start.site ?? ''))) {
      all.unshift({ job_id: start.job, site: start.site, submit_time: start.submit, state: '', job_name: '' })
    }
    return all.slice(0, 40)
  }, [data, start])
  if (loading && !data) return <Loader2 className="h-4 w-4 animate-spin" />
  if (!jobs.length) return <p className="text-sm text-muted-foreground">nomad has no recent jobs of yours. Choose &quot;Something else&quot;, and say which job in your message.</p>
  return (
    <select className={field} value={value} onChange={(e) => onChange(e.target.value)} aria-label="Which job">
      <option value="">Pick the job…</option>
      {jobs.map((j) => (
        <option key={jobKey(j)} value={jobKey(j)}>
          {j.job_id}{j.site ? ` on ${j.site}` : ''}{j.job_name ? ` · ${j.job_name}` : ''}{j.state ? ` · ${String(j.state).toLowerCase()}` : ''}
        </option>
      ))}
    </select>
  )
}

function Parts({ query, chosen, setChosen }) {
  const { data, loading, error } = useApi(query ? `/help/context?${query}` : null, { enabled: Boolean(query) })
  const parts = data?.parts || []
  useEffect(() => {
    // Everything that could be read goes, until they untick it.
    setChosen(new Set(parts.filter((p) => p.text).map((p) => p.key)))
  }, [data])     // eslint-disable-line react-hooks/exhaustive-deps
  if (!query) return null
  if (loading && !data) return <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Reading what can go with it…</p>
  if (error) return <Note>What could go with it couldn&apos;t be read ({error}). You can still send your message.</Note>
  if (!parts.length) return null
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">What goes with it</legend>
      <p className="text-xs text-muted-foreground">Read each part: only the ones you keep ticked are sent, as they are here.</p>
      {parts.map((p) => (
        <div key={p.key} className="rounded-md border border-border">
          <label className="flex items-start gap-2 px-3 py-2 text-sm">
            <input type="checkbox" className="mt-1" disabled={!p.text} checked={chosen.has(p.key)}
                   onChange={(e) => {
                     const next = new Set(chosen)
                     if (e.target.checked) next.add(p.key); else next.delete(p.key)
                     setChosen(next)
                   }} />
            <span>
              <span className="font-medium">{p.title}</span>
              <span className="block text-xs text-muted-foreground">{p.text ? PART_HELP[p.key] : `Not included: ${p.why}.`}</span>
            </span>
          </label>
          {p.text && (
            <pre className="max-h-56 overflow-auto whitespace-pre-wrap border-t border-border bg-muted/30 px-3 py-2 text-xs">{p.text}</pre>
          )}
        </div>
      ))}
    </fieldset>
  )
}

function AskForm({ team, start, onSent }) {
  const readOnly = Boolean(viewingAs())
  const [about, setAbout] = useState(start.about || (start.job ? 'job' : ''))
  const [job, setJob] = useState(start.job ? `${start.site ?? ''}|${start.job}|${start.submit ?? ''}` : '')
  const [subject, setSubject] = useState('')
  const [message, setMessage] = useState('')
  const [chosen, setChosen] = useState(new Set())
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const [sent, setSent] = useState(null)
  const [site, jobId, submit] = job ? job.split('|') : ['', '', '']
  const choice = { about, job: jobId || null, site: site || null, submit: submit || null, page: start.page }
  const query = contextQuery(choice)
  const wrong = problem({ subject, message, about, job: jobId })

  const go = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const got = await send('/help', {
        subject, message, about: about || null, job_id: about === 'job' ? jobId : null,
        site: about === 'job' ? (site || null) : null, submit_time: about === 'job' ? (submit || null) : null,
        page: chosen.has('page') ? start.page : null, include: [...chosen],
      })
      setSent(got)
      onSent?.(got)
    } catch (e) {
      setFailure(e.message)
    } finally {
      setBusy(false)
    }
  }

  if (sent) {
    return (
      <div className="space-y-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-5">
        <p className="flex items-center gap-2 font-medium"><CheckCircle2 className="h-5 w-5 text-emerald-500" />Sent: {sent.ref}</p>
        <p className="text-sm">{team} has it. You&apos;ll hear back by email and under My requests here.</p>
        {emailNote(sent.email_team, team) && <Note>{emailNote(sent.email_team, team)}</Note>}
        {emailNote(sent.email_you, 'you') && <p className="text-xs text-muted-foreground">{emailNote(sent.email_you, 'you')}</p>}
        <button type="button" className={plain} onClick={() => { setSent(null); setSubject(''); setMessage('') }}>Ask something else</button>
      </div>
    )
  }
  return (
    <div className="space-y-4 rounded-lg border border-border bg-card p-5">
      {readOnly && <Note>{READ_ONLY}</Note>}
      <label className="block space-y-1 text-sm">
        <span className="font-medium">What is it about?</span>
        <select className={field} value={about} onChange={(e) => setAbout(e.target.value)}>
          <option value="">Choose…</option>
          {ABOUT.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
      </label>
      {about === 'job' && <JobPicker value={job} onChange={setJob} start={start} />}
      <label className="block space-y-1 text-sm">
        <span className="font-medium">In a few words</span>
        <input className={field} value={subject} maxLength={SUBJECT_MAX} onChange={(e) => setSubject(e.target.value)}
               placeholder="My job stopped after an hour" />
      </label>
      <label className="block space-y-1 text-sm">
        <span className="font-medium">What happened, or what you need</span>
        <textarea className={cn(field, 'min-h-[8rem]')} value={message} maxLength={MESSAGE_MAX}
                  onChange={(e) => setMessage(e.target.value)}
                  placeholder="What you did, what you expected, what you saw instead. Error messages help most." />
      </label>
      <Parts query={query} chosen={chosen} setChosen={setChosen} />
      {failure && <Problem>{failure}</Problem>}
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={primary} disabled={busy || readOnly || Boolean(wrong)} onClick={go}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}Send to {team}
        </button>
        {wrong && <span className="text-xs text-muted-foreground">{wrong}</span>}
      </div>
    </div>
  )
}

// --- requests and their conversations ------------------------------------------------------

function Thread({ number, team, staff, mine }) {
  const { data, loading, error, refetch } = useApi(`/help/${number}`)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const [said, setSaid] = useState(null)
  const me = currentUser()?.username || ''
  const readOnly = Boolean(viewingAs())
  const req = data?.request
  if (loading && !data) return <Loader2 className="mx-auto my-4 h-4 w-4 animate-spin" />
  if (error || !req) return <Problem>That request couldn&apos;t be read ({error || 'not found'}).</Problem>
  const theirs = req.asked_by === me

  const act = async (url, body, words) => {
    setBusy(true)
    setFailure(null)
    setSaid(null)
    try {
      const got = await send(url, body)
      setText('')
      setSaid(words(got))
      refetch()
    } catch (e) {
      setFailure(e.message)
    } finally {
      setBusy(false)
    }
  }
  const sayIt = (side) => act(`/help/${number}/say`, { text, side: theirs ? null : side },
    (got) => (side === 'note' && !theirs ? 'Note kept (staff only).'
      : emailNote(got.email, theirs ? team : req.asked_by) || (theirs ? `Sent to ${team}.` : `Sent to ${req.asked_by}.`)))
  const stateIt = (state) => act(`/help/${number}/state`, { state }, () => null)

  return (
    <div className="space-y-3 rounded-lg border border-border bg-background p-4">
      <p className="text-xs text-muted-foreground">
        {req.ref} · asked by {theirs ? 'you' : req.asked_by} {day(req.asked_at)}
        {req.job ? ` · job ${req.job}${req.site ? ` on ${req.site}` : ''}` : ''} · {stateWords(req.state, team)}
      </p>
      {staff && req.context && (
        <details className="rounded-md border border-border">
          <summary className="cursor-pointer px-3 py-2 text-sm font-medium">What they attached</summary>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap border-t border-border bg-muted/30 px-3 py-2 text-xs">{req.context}</pre>
        </details>
      )}
      <ol className="space-y-2">
        {(req.messages || []).map((m, i) => (
          <li key={i} className={cn('rounded-md border px-3 py-2 text-sm',
            m.side === 'staff' ? 'border-brand-500/40 bg-brand-500/5' : m.side === 'note' ? 'border-dashed border-amber-500/50' : 'border-border')}>
            <p className="text-xs text-muted-foreground">{sideWords(m, me, team)}{m.side === 'staff' && staff ? ` (${m.by})` : ''} · {day(m.at)}</p>
            <p className="mt-1 whitespace-pre-wrap">{m.text}</p>
          </li>
        ))}
      </ol>
      {!readOnly && (mine || staff) && (
        <div className="space-y-2">
          <textarea className={cn(field, 'min-h-[5rem]')} value={text} maxLength={MESSAGE_MAX} onChange={(e) => setText(e.target.value)}
                    aria-label={theirs ? 'Your message' : 'Your answer'}
                    placeholder={theirs ? `Add something for ${team}` : `Your answer to ${req.asked_by} (emailed), or a note for staff`} />
          <div className="flex flex-wrap gap-2">
            {theirs ? (
              <button type="button" className={primary} disabled={busy || !text.trim()} onClick={() => sayIt('person')}>
                <Send className="h-4 w-4" />Send
              </button>
            ) : (
              <>
                <button type="button" className={primary} disabled={busy || !text.trim()} onClick={() => sayIt('staff')}>
                  <Send className="h-4 w-4" />Answer {req.asked_by}
                </button>
                <button type="button" className={plain} disabled={busy || !text.trim()} onClick={() => sayIt('note')}>Add a note (staff only)</button>
              </>
            )}
            {staff && !theirs && req.state !== 'answered' && <button type="button" className={plain} disabled={busy} onClick={() => stateIt('answered')}>Mark answered</button>}
            {req.state !== 'closed' && (theirs || staff) && <button type="button" className={plain} disabled={busy} onClick={() => stateIt('closed')}>{theirs ? 'Close it (solved)' : 'Close'}</button>}
            {staff && req.state === 'closed' && <button type="button" className={plain} disabled={busy} onClick={() => stateIt('open')}>Open it again</button>}
          </div>
        </div>
      )}
      {said && <p className="text-xs text-muted-foreground">{said}</p>}
      {failure && <Problem>{failure}</Problem>}
    </div>
  )
}

function Requests({ url, team, staff, mine, open, setOpen, empty }) {
  const { data, loading, error } = useApi(url)
  const me = currentUser()?.username || ''
  const rows = data?.requests || []
  if (loading && !data) return <Loader2 className="mx-auto my-6 h-4 w-4 animate-spin" />
  if (error) return <Problem>The requests couldn&apos;t be read ({error}).</Problem>
  if (!rows.length) return <p className="py-6 text-center text-sm text-muted-foreground">{empty}</p>
  return (
    <ul className="divide-y divide-border rounded-lg border border-border bg-card">
      {rows.map((r) => (
        <li key={r.number}>
          <button type="button" onClick={() => setOpen(open === r.number ? null : r.number)} aria-expanded={open === r.number}
                  className="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3 text-left hover:bg-accent">
            <span className="font-mono text-xs text-muted-foreground">{r.ref}</span>
            <span className="font-medium">{r.subject}</span>
            {staff && !mine && <span className="text-xs text-muted-foreground">{r.asked_by}</span>}
            <span className={cn('ml-auto text-xs', r.state === 'open' ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground')}>
              {stateWords(r.state, team)} · {lastWords(r, me, team)}
            </span>
          </button>
          {open === r.number && <div className="px-4 pb-4"><Thread number={r.number} team={team} staff={staff} mine={mine} /></div>}
        </li>
      ))}
    </ul>
  )
}

export function HelpPage() {
  const [params, setParams] = useSearchParams()
  const start = useMemo(() => fromQuery(params), [])      // eslint-disable-line react-hooks/exhaustive-deps
  const { data: config } = useApi('/help/config')
  const team = teamOf(config)
  const staff = isStaff() && !viewingAs()
  const [tab, setTab] = useState(start.request ? (staff ? 'all' : 'mine') : 'ask')
  const [open, setOpen] = useState(start.request)
  const [openOnly, setOpenOnly] = useState(true)
  const pick = (t) => { setTab(t); setOpen(null); if (params.get('request')) setParams({}) }
  const tabs = [['ask', 'Ask', LifeBuoy], ['mine', 'My requests', MessageSquare], ...(staff ? [['all', 'All requests', Inbox]] : [])]

  if (config && config.available === false) {
    return <div className="mx-auto mt-16 max-w-md"><Note>{config.why}</Note></div>
  }
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex items-center gap-3">
        <LifeBuoy className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{askLabel(team)}</h1>
      </div>
      <p className="-mt-3 max-w-3xl text-sm text-muted-foreground">
        A question or a problem with the clusters, your jobs, your storage or software: {team} gets it with a
        number, and the answer comes back here and by email.
        {isAdmin() && <> A problem with NØMAÐ itself? <Link to="/issue" className="text-brand-500 hover:underline">Report it to its developers</Link>.</>}
      </p>
      {staff && config?.problems?.length > 0 && <Note>nomad.toml: {config.problems.join('; ')}</Note>}
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sections of this page">
        {tabs.map(([id, label, Icon]) => (
          <button key={id} type="button" onClick={() => pick(id)} aria-pressed={tab === id}
                  className={cn('flex items-center gap-2 rounded-full border px-3 py-1 text-sm transition-colors',
                    tab === id ? 'border-brand-500/60 bg-brand-500/10 font-medium text-foreground'
                      : 'border-border text-muted-foreground hover:bg-accent hover:text-foreground')}>
            <Icon className="h-4 w-4" aria-hidden="true" />{label}
          </button>
        ))}
      </div>
      {tab === 'ask' && <AskForm team={team} start={start} />}
      {tab === 'mine' && (
        <Requests url="/help/mine" team={team} staff={staff} mine open={open} setOpen={setOpen}
                  empty={`No requests of yours yet. Ask ${team} anything from the Ask tab.`} />
      )}
      {tab === 'all' && staff && (
        <div className="space-y-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />Not closed only
          </label>
          <Requests url={`/help/all${openOnly ? '?open=true' : ''}`} team={team} staff open={open} setOpen={setOpen}
                    empty={openOnly ? 'No open requests.' : 'No requests in the last year.'} />
        </div>
      )}
    </div>
  )
}

export default HelpPage

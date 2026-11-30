// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Acting on the interactive server's sessions, for administrators (fix 104;
// nomad 1.43 on the hub and on the server's site): suspend a person's RStudio
// session or stop their Jupyter server, clear the stale ones, restart RStudio
// or JupyterHub. Each first asks the server what it would do (a dry run: the
// command, as whom, and anything in the way); nothing changes until it is
// confirmed. The site does it through its nomad agent; the audit log has who
// asked before anything runs, and the Console applies only a request it has
// just shown.
import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, ChevronDown, Loader2, PauseCircle, RefreshCw, RotateCcw, Square, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { commandText } from '@/lib/nodeActions'
import {
  answerOf, clearParams, countProblem, hoursProblem, idleWords, keyOf, kindOf, needsCount,
  readiness, sentence, serviceWords, staleWords, stopParams, verbOf, waitFor,
} from '@/lib/interactiveActions'

const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }
const gb = (mb) => ((mb || 0) / 1024).toFixed(1)
const age = (h) => (h == null ? '—' : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`)
const MOST_SHOWN = 60

// The catalog, once per page load.
let catalog = null
export function useInteractiveReady(site) {
  const [ready, setReady] = useState(null)
  useEffect(() => {
    catalog ||= fetch('/api/actions').then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((d) => {
        if (!d) catalog = null                 // ask again next time
        return d
      })
    let on = true
    catalog?.then((d) => on && setReady(readiness(d, site)))
    return () => { on = false }
  }, [site])
  return ready
}

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms))

// Start one run and wait for it to end: { run } or { refused } in words.
export async function runAndWait(body, live, waitMs) {
  let res
  try {
    res = await fetch('/api/actions/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  } catch (err) {
    return { refused: err.message }
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) return { refused: typeof data.detail === 'string' ? data.detail : `Refused (HTTP ${res.status}).` }
  const t0 = Date.now()
  while (Date.now() - t0 < waitMs) {
    await sleep(1000)
    if (!live.current) return null
    try {
      const r = await fetch(`/api/actions/runs/${data.run.id}`)
      if (r.status === 404) return { refused: 'The Console restarted and forgot the run: look again.' }
      if (r.ok) {
        const { run } = await r.json()
        if (run.status !== 'running' && run.status !== 'cancelling') return { run }
      }
    } catch { /* the network: ask again */ }
  }
  return { refused: 'No answer from the server yet: Admin > Actions shows the run when it ends.' }
}

// The live look at the server: interactive.sessions, run when asked (each run
// is in the audit log, so never on a timer).
export function useLook(site, ready) {
  const [look, setLook] = useState(null)
  const [looking, setLooking] = useState(false)
  const [error, setError] = useState(null)
  const live = useRef(true)
  useEffect(() => () => { live.current = false }, [])
  const ask = async () => {
    if (!ready?.ok || looking) return
    setLooking(true); setError(null)
    const got = await runAndWait({ action: 'interactive.sessions', site, params: {} }, live,
      waitFor(ready, 'interactive.sessions'))
    if (!got || !live.current) return
    setLooking(false)
    if (got.refused) { setError(got.refused); return }
    const a = answerOf(got.run)
    if (a.error) setError(a.error)
    else setLook({ ...a, at: new Date() })
  }
  return { look, looking, error, ask }
}

function Lines({ a, skip = null }) {
  return (
    <>
      {(a.notes || []).filter((n) => !skip || !skip.test(n)).map((n) => <div key={n} className="text-amber-400">{n}</div>)}
      {(a.problems || []).map((p) => (
        <div key={p} className="flex items-start gap-1.5 text-red-400"><XCircle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{p}</span></div>
      ))}
      {a.command && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            The command {a.applied ? 'it ran' : 'it would run'}{a.runs_as ? `, as ${a.runs_as}` : ''}{a.host ? ` on ${a.host}` : ''}
          </summary>
          <pre className="mt-1 whitespace-pre-wrap break-all font-mono text-[11px] text-muted-foreground">{commandText(a.command)}</pre>
        </details>
      )}
    </>
  )
}

function StopAnswer({ a }) {
  const s = a.session || {}
  return (
    <div className="space-y-1.5 text-xs">
      {!a.applied && <div><span className="text-muted-foreground">{s.user}'s {s.kind}: </span>{sentence(a.does)}</div>}
      <Lines a={a} />
    </div>
  )
}

function ClearAnswer({ a }) {
  const list = a.stale || []
  return (
    <div className="space-y-1.5 text-xs">
      {!a.applied && (
        <div>
          {list.length
            ? <>Idle {a.hours} hours or more: {staleWords(list)}. RStudio sessions are suspended (R saves each; it
                comes back when its person next opens RStudio); Jupyter servers are stopped as their person, with
                their kernels.</>
            : <>No session has been idle {a.hours} hours.</>}
          <span className="text-muted-foreground"> Of {a.sessions} sessions now, nomad has watched {a.watched} long enough to say.</span>
        </div>
      )}
      {!a.applied && list.length > 0 && (
        <ul className="max-h-48 overflow-y-auto space-y-0.5 font-mono text-[11px] text-muted-foreground">
          {list.map((s) => (
            <li key={keyOf(s)} className={s.why_not ? 'text-amber-400/80' : ''}>
              {s.user} · {s.kind} · {idleWords(s.idle_hours, s.idle_at_least)} · open {age(s.age_hours)}{s.why_not ? ' · left alone' : ''}
            </li>
          ))}
        </ul>
      )}
      {a.applied && (a.results || []).length > 0 && (
        <ul className="max-h-48 overflow-y-auto space-y-0.5 font-mono text-[11px]">
          {a.results.map((r) => (
            <li key={`${r.pid}:${r.started}`} className={r.ok ? 'text-muted-foreground' : 'text-red-400'}>
              {r.user} · {r.kind} · {r.said}
            </li>
          ))}
        </ul>
      )}
      <Lines a={{ ...a, command: null }} />
    </div>
  )
}

function RestartAnswer({ a }) {
  return (
    <div className="space-y-1.5 text-xs">
      {!a.applied && (
        <div>
          <span className="text-muted-foreground">{a.unit} now: </span>
          {serviceWords({ unit: a.unit, found: a.state != null, state: a.state, since: a.since })}.
          {' '}{sentence(a.does)}
        </div>
      )}
      <Lines a={a} skip={/--servers/} />
    </div>
  )
}

// One request: a look first, then, confirmed, the change.
function Flow({ site, ready, action, params, problem, intro, verb, going, tone = 'amber', Answer, onClose, onDone }) {
  const [step, setStep] = useState('form')       // form, looking, looked, checking, applying, done
  const [answer, setAnswer] = useState(null)
  const [refused, setRefused] = useState(null)
  const [typed, setTyped] = useState('')
  const live = useRef(true)
  useEffect(() => () => { live.current = false }, [])
  const asked = JSON.stringify(params)
  useEffect(() => { setStep((s) => (s === 'looked' ? 'form' : s)); setAnswer((a) => (a?.applied ? a : null)) }, [asked])
  const busy = ['looking', 'checking', 'applying'].includes(step)
  const count = needsCount(answer)
  const counted = count ? countProblem(typed, answer.asks) : null

  const once = async (p, apply) => {
    const got = await runAndWait({ action, site, params: { ...p, apply } }, live, waitFor(ready, action))
    if (!got || !live.current) return null
    if (got.refused) { setRefused(got.refused); setStep('form'); return null }
    return answerOf(got.run)
  }
  const look = async () => {
    setStep('looking'); setRefused(null); setAnswer(null); setTyped('')
    const a = await once(params, false)
    if (!a) return
    setAnswer(a); setStep(a.error ? 'form' : 'looked')
  }
  // Anything but an answer to the apply: look again (the Console applies only
  // what it has just shown, once).
  const apply = async () => {
    setRefused(null)
    let p = params
    if (count) {                                 // the number said, checked by the server first
      p = { ...params, servers: Number(typed) }
      setStep('checking')
      const again = await once(p, false)
      if (!again) return
      if (again.error || !again.ok) { setAnswer(again); setTyped(''); setStep(again.error ? 'form' : 'looked'); return }
    }
    setStep('applying')
    const a = await once(p, true)
    if (!a) return
    setAnswer(a); setStep(a.error ? 'form' : 'done')
    if (a.applied && onDone) onDone(a)
  }
  const toneClass = tone === 'red' ? 'bg-red-600 hover:bg-red-700' : 'bg-amber-600 hover:bg-amber-700'

  return (
    <div className="space-y-2">
      {intro && step === 'form' && !answer && <div className="text-xs text-muted-foreground">{intro}</div>}
      {answer && !answer.error && <Answer a={answer} />}
      {answer?.error && (
        <div className="flex items-start gap-1.5 text-xs text-red-400"><AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{answer.error}</span></div>
      )}
      {refused && (
        <div className="flex items-start gap-1.5 text-xs text-red-400"><AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{refused}</span></div>
      )}
      {(step === 'looked' || step === 'checking') && count && answer?.ok && (
        <div className="space-y-1">
          <label htmlFor={`count-${action}`} className="block text-xs">
            Restarting JupyterHub stops {answer.asks} people's servers. Type {answer.asks} to say so:
          </label>
          <input id={`count-${action}`} type="text" inputMode="numeric" value={typed} autoComplete="off"
            disabled={busy} style={inputStyle} onChange={(e) => setTyped(e.target.value.replace(/[^0-9]/g, ''))}
            className="w-24 rounded-md border border-border px-2 py-1 text-sm tabular-nums" />
          {typed && counted && <div className="text-xs text-red-400">{counted}</div>}
        </div>
      )}
      {step === 'done' && answer && !answer.error && (
        <div className={cn('flex items-start gap-1.5 text-xs', answer.ok ? 'text-emerald-400' : 'text-red-400')}>
          {answer.ok ? <CheckCircle2 className="h-3.5 w-3.5 mt-px shrink-0" /> : <XCircle className="h-3.5 w-3.5 mt-px shrink-0" />}
          <span>
            {answer.ok ? 'Done' : 'Not done'}: {answer.said}
            {answer.ok && (
              <span className="text-muted-foreground"> This page shows sessions as last collected: it catches up at the
                next collection and sync (within about 20 minutes).</span>
            )}
          </span>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {(step === 'form' || step === 'looking') && (
          <button type="button" onClick={look} disabled={busy || Boolean(problem)}
            className="flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs hover:border-brand-500 disabled:opacity-50">
            {step === 'looking' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {step === 'looking' ? `Asking ${site}…` : 'Look first'}
          </button>
        )}
        {(step === 'looked' || step === 'checking' || step === 'applying') && answer?.ok && !answer.applied && (
          <button type="button" onClick={apply} disabled={busy || Boolean(counted)}
            className={cn('flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50', toneClass)}>
            {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {step === 'checking' ? 'Checking the count again…' : step === 'applying' ? going : verb}
          </button>
        )}
        {onClose && (
          <button type="button" onClick={onClose} disabled={busy}
            className="rounded-md px-2 py-1.5 text-xs text-muted-foreground hover:text-foreground disabled:opacity-50">
            {step === 'done' ? 'Close' : 'Cancel'}
          </button>
        )}
      </div>
    </div>
  )
}

// One session's Suspend… or Stop…, and its flow beneath it: a row in columns
// on a wide screen, wrapping on a phone.
const COLUMNS = 'sm:grid sm:grid-cols-[minmax(4rem,8rem)_minmax(6.5rem,9rem)_4.5rem_6.5rem_8rem_1fr] sm:gap-x-3'

function SessionRow({ s, site, ready, index, canAct, staleHours, onChanged }) {
  const [open, setOpen] = useState(false)
  const live = index?.get(keyOf(s))
  const verb = verbOf(s)
  // How long idle: the live look's when there is one, else the last collection's (synced).
  const idle = index ? live : s
  const inUse = idle?.idle_hours != null && !idle.idle_at_least && idle.idle_hours < (staleHours ?? 24)
  const acts = canAct && (!index || live)
  return (
    <li className="py-1">
      {/* The whole row opens it (the button is what a keyboard or screen reader uses). */}
      <div onClick={acts ? () => setOpen(!open) : undefined}
        className={cn('flex flex-wrap items-baseline gap-x-3 gap-y-0.5 rounded px-1 -mx-1', COLUMNS,
          acts && 'cursor-pointer hover:bg-muted/30')}>
        <span className="text-foreground font-medium break-all">{s.user}</span>
        <span>{kindOf(s)}</span>
        <span className="sm:text-right tabular-nums">{gb(live?.mem_mb ?? s.mem_mb)} GB</span>
        <span className="sm:text-right">open {age(live?.age_hours ?? s.age_hours)}</span>
        <span className={cn('sm:text-right', index && !live && 'italic', inUse && 'text-emerald-400')}>
          {index && !live ? 'ended since' : idle?.idle_hours != null ? idleWords(idle.idle_hours, idle.idle_at_least) : ''}
        </span>
        <span className="ml-auto sm:ml-0 sm:text-right">
          {acts && (
            <button type="button" onClick={(e) => { e.stopPropagation(); setOpen(!open) }} aria-expanded={open}
              aria-label={`${verb} ${s.user}'s ${kindOf(s)} session`}
              className={cn('inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors',
                open ? 'border-amber-500 text-amber-400' : 'border-border hover:border-amber-500 hover:text-amber-400')}>
              {verb === 'Suspend' ? <PauseCircle className="h-3 w-3" /> : <Square className="h-3 w-3" />} {verb}…
            </button>
          )}
        </span>
      </div>
      {open && (
        <div className="mt-1.5 mb-1 rounded-md border border-border p-2.5">
          <Flow site={site} ready={ready} action="interactive.stop" params={stopParams(s)}
            intro={verb === 'Suspend'
              ? `Workbench suspends ${s.user}'s RStudio session: R saves it, and it comes back as it was when they next open RStudio.`
              : kindOf(s) === 'Jupyter Server'
                ? `${s.user}'s Jupyter server is stopped, as them, with its kernels: what they last saved stays.`
                : `${s.user}'s kernel is stopped, as them: the notebook offers to start a new one.`}
            verb={`${verb} it now`} going={verb === 'Suspend' ? 'Suspending…' : 'Stopping…'}
            Answer={StopAnswer} onClose={() => setOpen(false)} onDone={onChanged} />
        </div>
      )}
    </li>
  )
}

export function SessionTable({ sessions, site, ready, index, canAct, staleHours, onChanged }) {
  if (!sessions.length) return <div className="text-xs text-muted-foreground">No sessions.</div>
  return (
    <div className="text-xs text-muted-foreground">
      <ul className="divide-y divide-border/40">
        {sessions.slice(0, MOST_SHOWN).map((s) => (
          <SessionRow key={keyOf(s)} s={s} site={site} ready={ready} index={index} canAct={canAct}
            staleHours={staleHours} onChanged={onChanged} />
        ))}
      </ul>
      {sessions.length > MOST_SHOWN && (
        <div className="mt-1">… and {sessions.length - MOST_SHOWN} more.</div>
      )}
    </div>
  )
}

function ClearFlow({ site, ready, hoursDefault, onClose, onDone }) {
  const [hours, setHours] = useState(String(hoursDefault ?? 24))
  const [kind, setKind] = useState('all')
  const problem = hoursProblem(hours)
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-3 text-xs">
        <label className="space-y-1">
          <span className="block text-muted-foreground">Idle at least (hours)</span>
          <input type="text" inputMode="numeric" value={hours} style={inputStyle}
            onChange={(e) => setHours(e.target.value.replace(/[^0-9]/g, ''))}
            className="w-20 rounded-md border border-border px-2 py-1 text-sm tabular-nums" />
        </label>
        <label className="space-y-1">
          <span className="block text-muted-foreground">Which</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)} style={inputStyle}
            className="rounded-md border border-border px-2 py-1 text-sm">
            <option value="all">RStudio and Jupyter</option>
            <option value="rstudio">RStudio only</option>
            <option value="jupyter">Jupyter only</option>
          </select>
        </label>
      </div>
      {hours && problem && <div className="text-xs text-red-400">{problem}</div>}
      <Flow site={site} ready={ready} action="interactive.clear" params={clearParams(hours || 0, kind)} problem={problem}
        intro="First the server lists the sessions idle that long, by when each last used CPU; nothing changes until you confirm."
        verb="Clear them now" going="Clearing…" Answer={ClearAnswer} onClose={onClose} onDone={onDone} />
    </div>
  )
}

// The server: the live look, and clearing and restarting.
export function ServerPanel({ site, ready, look, looking, lookError, onLook, onChanged }) {
  const [open, setOpen] = useState(null)        // clear, rstudio, jupyter
  const sv = look?.services || {}
  const toggle = (w) => setOpen(open === w ? null : w)
  const button = (w, Icon, label) => (
    <button type="button" onClick={() => toggle(w)} aria-expanded={open === w}
      className={cn('flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors',
        open === w ? 'border-amber-500 text-amber-400' : 'border-border hover:border-amber-500 hover:text-amber-400')}>
      <Icon className="h-3.5 w-3.5" /> {label}
    </button>
  )
  return (
    <section aria-label={`Acting on ${site}`} className="rounded-lg border border-border bg-card p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-medium text-muted-foreground uppercase tracking-wide">On {site} now</h2>
        <InfoTip label={`Acting on ${site}'s sessions`}>
          The page above is as last collected (every few minutes, then synced). Looking asks {site} itself, through
          its nomad agent: the sessions open this moment, how long each has been idle (when it last used CPU, as
          nomad watches it), and its two services. Every action first says what it would do; nothing changes until
          you confirm, and the audit log keeps who asked.
        </InfoTip>
        <button type="button" onClick={onLook} disabled={looking}
          className="ml-auto flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs hover:border-brand-500 disabled:opacity-50">
          {looking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          {looking ? `Asking ${site}…` : look ? 'Look again' : 'Look now'}
        </button>
      </div>
      {!look && !lookError && (
        <p className="text-xs text-muted-foreground">
          Look now asks {site} itself: the sessions open this moment, how long each has been idle, and its two services.
        </p>
      )}
      {lookError && (
        <div className="flex items-start gap-1.5 text-xs text-red-400"><AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{lookError}</span></div>
      )}
      {look && (
        <div className="space-y-1 text-xs">
          <div>
            {look.sessions.length} sessions open at {look.at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}
            {' · '}<span className={look.stale ? 'text-amber-400' : ''}>{look.stale} idle {look.stale_hours} hours or more</span>
            {look.watched < look.sessions.length && (
              <span className="text-muted-foreground"> · {look.sessions.length - look.watched} not watched long enough to say</span>
            )}
          </div>
          <div className="text-muted-foreground">
            RStudio: <span className="text-foreground">{serviceWords(sv.rstudio)}</span>
            {' · '}JupyterHub: <span className="text-foreground">{serviceWords(sv.jupyter)}</span>
            {sv.jupyter?.stops_servers === false ? ' (a restart keeps people’s servers)' : sv.jupyter?.found ? ' (a restart stops every person’s server)' : ''}
          </div>
          {(look.problems || []).map((p) => (
            <div key={p} className="flex items-start gap-1.5 text-red-400"><XCircle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{p}</span></div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {button('clear', RotateCcw, 'Clear stale sessions…')}
        {button('rstudio', RefreshCw, 'Restart RStudio…')}
        {button('jupyter', RefreshCw, 'Restart JupyterHub…')}
      </div>
      {open && (
        <div className="border-t border-border pt-3">
          {open === 'clear' && <ClearFlow key="clear" site={site} ready={ready} hoursDefault={look?.stale_hours} onClose={() => setOpen(null)} onDone={onChanged} />}
          {open === 'rstudio' && (
            <Flow key="rstudio" site={site} ready={ready} action="interactive.restart" params={{ service: 'rstudio' }}
              intro="systemd restarts RStudio Workbench. People connected reconnect; first the server says how many sessions are open."
              verb="Restart RStudio now" going="Restarting RStudio…" tone="red" Answer={RestartAnswer} onClose={() => setOpen(null)} onDone={onChanged} />
          )}
          {open === 'jupyter' && (
            <Flow key="jupyter" site={site} ready={ready} action="interactive.restart" params={{ service: 'jupyter' }}
              intro="systemd restarts JupyterHub. Unless its configuration keeps them, that stops every person's server: first the server says how many."
              verb="Restart JupyterHub now" going="Restarting JupyterHub…" tone="red" Answer={RestartAnswer} onClose={() => setOpen(null)} onDone={onChanged} />
          )}
        </div>
      )}
    </section>
  )
}

// What an issue means, in more words than its heading.
function Explain({ issue, thresholds, site }) {
  const h = thresholds?.idle_session_hours ?? 24
  if (issue === 'stale') {
    return (
      <p>
        Open at least {h} hours and idle at least that long: no CPU used since (2% of a core between two of
        nomad's readings, every few minutes). A session open before nomad began watching it (nomad 1.43) is idle
        "or more": since then at least; until that reaches {h} hours, ps's average over the session's whole life
        decides. A suspended RStudio session gives back its memory and comes back as it was when its person next
        opens RStudio; a stopped Jupyter server keeps what was last saved. Clearing does that to every stale
        session at once; one at a time, open a person's row below.
      </p>
    )
  }
  if (issue === 'memory') {
    return (
      <p>
        Each holds at least {gb(thresholds?.memory_hog_mb ?? 4096)} GB of the server's memory (resident, as of the
        last collection), memory no one else's session can use. One that is computing may need it; one idle for
        days is the one to suspend. Suspending an RStudio session saves its R workspace to disk first, which takes
        longer the more it holds.
      </p>
    )
  }
  return (
    <p>
      These people each have more than {thresholds?.max_idle_sessions ?? 5} sessions that read as idle: often
      browser tabs left behind, each holding memory and a process. Below are their idle ones; their active sessions
      are left out.
    </p>
  )
}

// An issue on the page, opened: what it means, the sessions, and what can be done.
export function IssueDetails({ issue, data, site, ready, canAct, onChanged }) {
  const [clearing, setClearing] = useState(false)
  return (
    <div className="mt-3 space-y-3 border-t border-border/60 pt-3 text-xs text-muted-foreground">
      <Explain issue={issue} thresholds={data.thresholds} site={site} />
      {canAct && issue === 'stale' && (
        <div className="rounded-md border border-border p-2.5 space-y-2">
          {!clearing ? (
            <button type="button" onClick={() => setClearing(true)}
              className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-foreground hover:border-amber-500 hover:text-amber-400">
              <RotateCcw className="h-3.5 w-3.5" /> Clear every stale session…
            </button>
          ) : (
            <ClearFlow site={site} ready={ready} hoursDefault={data.thresholds?.idle_session_hours}
              onClose={() => setClearing(false)} onDone={onChanged} />
          )}
        </div>
      )}
    </div>
  )
}

// An issue's heading, as a button that opens its details (``after``: beside
// it, outside the button: a count, an InfoTip).
export function IssueToggle({ open, onToggle, children, after = null, className, more = 'What this means' }) {
  return (
    <div className={cn('flex flex-wrap items-center gap-2 font-medium text-sm', className)}>
      <button type="button" onClick={onToggle} aria-expanded={open}
        className="inline-flex items-center gap-2 text-left hover:underline underline-offset-2">
        {children}
      </button>
      {after}
      <button type="button" onClick={onToggle} tabIndex={-1} aria-hidden="true"
        className="ml-auto inline-flex items-center gap-1 text-xs font-normal text-muted-foreground hover:text-foreground">
        {open ? 'Hide' : more}
        <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
      </button>
    </div>
  )
}

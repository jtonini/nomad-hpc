// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Draining a node and resuming it, for administrators (fix 85; nomad 1.31 on
// the hub and on the node's site). First a look: what Slurm says of the node
// now, the jobs running there, and the command the site would run. Then,
// asked, the change, and what Slurm says after. The site does it through its
// agent; the audit log has who asked before anything runs, and the Console
// applies only a request it has just shown.
import { useEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { AlertTriangle, CheckCircle2, Loader2, PauseCircle, PlayCircle, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { REASON_MAX, answerOf, commandText, fitting, reasonProblem, stateWords, whatHappens } from '@/lib/nodeActions'

const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }
const WAIT_MS = 200000              // the site has 180 seconds for it

// The catalog, once per page load: whether this Console's nomad has the two
// actions, and the sites it can reach.
let catalog = null
function useCatalog() {
  const [info, setInfo] = useState(null)
  useEffect(() => {
    catalog ||= fetch('/api/actions').then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((d) => {
        if (!d) catalog = null                 // ask again next time
        return d
      })
    let on = true
    catalog?.then((d) => on && setInfo(d && d.available ? {
      ok: (d.catalog || []).some((a) => a.name === 'node.drain'), sites: d.targets?.sites || [] } : { ok: false }))
    return () => { on = false }
  }, [])
  return info
}

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms))

// Start one run and wait for it to end: { run } or { refused } in words.
async function runAndWait(body, live) {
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
  while (Date.now() - t0 < WAIT_MS) {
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
  return { refused: 'No answer from the site yet: Admin > Actions shows the run when it ends.' }
}

function Answer({ a, site }) {
  const b = a.before || {}
  const jobs = a.jobs || []
  return (
    <div className="space-y-2 text-xs">
      {/* Applied: the line below the answer says what Slurm has now. */}
      {!a.applied && <div>
        <span className="text-muted-foreground">Slurm on {site} now: </span>
        <span className="font-medium">{stateWords(b)}</span>
        {b.state && (b.flags || []).length > 0 && <span className="text-muted-foreground"> ({b.state})</span>}
        {b.cpus_total != null && <span className="text-muted-foreground">, {b.cpus_alloc || 0} of {b.cpus_total} cores in use</span>}
      </div>}
      {b.reason && !a.applied && (
        <div className="text-muted-foreground">
          Its reason: <span className="text-foreground">{b.reason}</span>
          {(b.reason_user || b.reason_time) && ` (set${b.reason_user ? ` by ${b.reason_user}` : ''}${b.reason_time ? ` on ${b.reason_time.replace('T', ' ')}` : ''})`}
        </div>
      )}
      {a.jobs_running != null && (
        <div>
          <span className="text-muted-foreground">{a.jobs_running} {a.jobs_running === 1 ? 'job' : 'jobs'} running there</span>
          {jobs.length > 0 && (
            <ul className="mt-1 space-y-0.5 font-mono text-[11px]">
              {jobs.slice(0, 10).map((j) => (
                <li key={j.job}>{j.job} · {j.user} · {j.cpus ?? '?'} cores{j.nodes > 1 ? ` on ${j.nodes} nodes` : ''} · {j.left} left</li>
              ))}
              {a.jobs_running > 10 && <li className="text-muted-foreground">… and {a.jobs_running - 10} more</li>}
            </ul>
          )}
        </div>
      )}
      {!a.applied && <div>{whatHappens(a)}</div>}
      {a.what === 'drain' && a.slurm_reason && !a.applied && (
        <div className="text-muted-foreground">Slurm will keep as its reason: <span className="text-foreground">{a.slurm_reason}</span></div>
      )}
      {(a.notes || []).map((n) => <div key={n} className="text-amber-400">{n}</div>)}
      {(a.problems || []).map((p) => (
        <div key={p} className="flex items-start gap-1.5 text-red-400"><XCircle className="h-3.5 w-3.5 mt-px shrink-0" /><span className="break-words">{p}</span></div>
      ))}
      {a.command && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            The command {a.applied ? 'it ran' : 'it would run'}{a.runs_as ? `, as ${a.runs_as === 'self' ? a.account : a.runs_as}` : ''}
            {a.host ? ` on ${a.host}` : ''}
          </summary>
          <pre className="mt-1 whitespace-pre-wrap break-all font-mono text-[11px] text-muted-foreground">{commandText(a.command)}</pre>
        </details>
      )}
    </div>
  )
}

export function NodeActions({ site, node, state }) {
  const w = useWords()
  const info = useCatalog()
  const [what, setWhat] = useState(null)        // drain or resume, while the form is open
  const [reason, setReason] = useState('')
  const [step, setStep] = useState('form')      // form, looking, looked, applying, done
  const [answer, setAnswer] = useState(null)
  const [refused, setRefused] = useState(null)
  const live = useRef(true)
  useEffect(() => () => { live.current = false }, [])

  if (!info?.ok || !site || !node || !info.sites.includes(site)) return null
  const fit = fitting(state)
  const problem = reasonProblem(reason)
  const busy = step === 'looking' || step === 'applying'

  const open = (w) => { setWhat(w); setReason(''); setStep('form'); setAnswer(null); setRefused(null) }
  const close = () => { if (!busy) setWhat(null) }
  const ask = async (apply) => {
    setStep(apply ? 'applying' : 'looking'); setRefused(null)
    if (!apply) setAnswer(null)
    const got = await runAndWait({ action: `node.${what}`, site,
      params: { node, reason: reason.trim(), apply } }, live)
    if (!got || !live.current) return
    // Anything but an answer to an apply: look again (the Console applies only
    // what it has just shown, once).
    if (got.refused) {
      setRefused(got.refused)
      setStep('form')
      return
    }
    const a = answerOf(got.run)
    setAnswer(a)
    setStep(a.error ? 'form' : apply ? 'done' : 'looked')
  }
  const verb = what === 'drain' ? 'Drain' : 'Resume'

  return (
    <div className="rounded-md border border-border p-2.5 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[10px] uppercase tracking-wider text-muted-foreground flex items-center gap-1">
          In Slurm
          <InfoTip label="Draining and resuming a node">
            Draining: no new job starts on the node; the jobs running there run to their end. Slurm keeps the
            reason, with your {w.username}. Resuming: a drained or down node takes jobs again. First the site says what
            Slurm has now and what it would run; nothing changes until you confirm. The site does it through its
            nomad agent, and the audit log keeps who asked.
          </InfoTip>
        </span>
        {fit.drain && (
          <button type="button" onClick={() => open('drain')} disabled={busy}
            className={cn('ml-auto flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors',
              what === 'drain' ? 'border-amber-500 text-amber-400' : 'border-border hover:border-amber-500 hover:text-amber-400')}>
            <PauseCircle className="h-3.5 w-3.5" /> Drain…
          </button>
        )}
        {fit.resume && (
          <button type="button" onClick={() => open('resume')} disabled={busy}
            className={cn('flex items-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors', !fit.drain && 'ml-auto',
              what === 'resume' ? 'border-emerald-500 text-emerald-400' : 'border-border hover:border-emerald-500 hover:text-emerald-400')}>
            <PlayCircle className="h-3.5 w-3.5" /> Resume…
          </button>
        )}
      </div>

      {what && (
        <div className="space-y-2 border-t border-border pt-2">
          <label htmlFor="node-reason" className="block text-xs text-muted-foreground">
            {what === 'drain'
              ? `Why: Slurm keeps it as the node's reason, followed by your ${w.username}`
              : "Why: kept in the logs (Slurm drops the node's reason when it resumes)"}
          </label>
          <input id="node-reason" type="text" value={reason} maxLength={REASON_MAX} autoComplete="off" spellCheck
            disabled={busy || step === 'done'} style={inputStyle}
            onChange={(e) => { setReason(e.target.value); if (step === 'looked') { setStep('form'); setAnswer(null) } }}
            placeholder={what === 'drain' ? 'disk errors on sda; back after the swap' : 'disk replaced'}
            className="w-full rounded-md border border-border px-3 py-1.5 text-sm" />
          {reason && problem && <div className="text-xs text-red-400">{problem}</div>}

          {answer && !answer.error && <Answer a={answer} site={site} />}
          {answer?.error && (
            <div className="flex items-start gap-1.5 text-xs text-red-400"><AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" />{answer.error}</div>
          )}
          {refused && (
            <div className="flex items-start gap-1.5 text-xs text-red-400"><AlertTriangle className="h-3.5 w-3.5 mt-px shrink-0" />{refused}</div>
          )}

          {step === 'done' && answer && !answer.error && (
            <div className={cn('flex items-start gap-1.5 text-xs', answer.ok ? 'text-emerald-400' : 'text-red-400')}>
              {answer.ok ? <CheckCircle2 className="h-3.5 w-3.5 mt-px shrink-0" /> : <XCircle className="h-3.5 w-3.5 mt-px shrink-0" />}
              <span>
                {answer.ok ? 'Done' : 'Not done'}: {answer.said}
                {answer.ok && (
                  <span className="text-muted-foreground"> This page shows the node as last collected: it catches up at
                    the next collection and sync (within about 20 minutes).</span>
                )}
              </span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {(step === 'form' || step === 'looking') && (
              <button type="button" onClick={() => ask(false)} disabled={busy || Boolean(problem)}
                className="flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs hover:border-brand-500 disabled:opacity-50">
                {step === 'looking' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {step === 'looking' ? `Asking ${site}…` : 'Look first'}
              </button>
            )}
            {(step === 'looked' || step === 'applying') && answer?.ok && !answer.applied && (
              <button type="button" onClick={() => ask(true)} disabled={busy}
                className={cn('flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50',
                  what === 'drain' ? 'bg-amber-600 hover:bg-amber-700' : 'bg-emerald-600 hover:bg-emerald-700')}>
                {step === 'applying' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {step === 'applying' ? `${what === 'drain' ? 'Draining' : 'Resuming'} ${node}…` : `${verb} ${node} now`}
              </button>
            )}
            <button type="button" onClick={close} disabled={busy}
              className="rounded-md px-2 py-1.5 text-xs text-muted-foreground hover:text-foreground disabled:opacity-50">
              {step === 'done' ? 'Close' : 'Cancel'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

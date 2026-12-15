// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Each lab's members by NetID (fix 46): what each ran over the window and
// what they have running now. A PI sees the labs they lead, and a research
// assistant the labs they assist (fix 59); staff see every lab nomad.toml
// names. /api/v1/lab holds them to it. The PI and administrators also say
// who is a research assistant (POST /api/v1/lab/assistant).
import { Fragment, useEffect, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Link, useSearchParams } from 'react-router-dom'
import { ChevronDown, Eye, Loader2, Users, X } from 'lucide-react'
import { forgetAnswers, useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { LAB_SORTS, attentionShown, labsByActivity, membersByActivity, sortLabs } from '@/lib/dashLinks'
import { jobLink } from '@/lib/jobs'
import { nextSort, sortRows } from '@/lib/sort'
import { SortTh } from '@/components/common/SortTh'
import { READ_ONLY, currentUser, isStaff, startPiView, startViewAs, viewingAs } from '@/lib/session'
import { LabShare } from '@/components/LabShare'
import { LabCheck } from '@/components/LabCheck'
import { LabAccounts } from '@/components/LabAccounts'
import { ViewAsButton as ViewAs, mayViewAs } from '@/components/common/ViewAsButton'
import { JobsNow, Chip } from '@/components/JobsNow'
import { PersonStorage } from '@/components/StorageUse'
import { Score, ScoreBar, Change, DIM_NAMES, DIM_ORDER, plural } from '@/components/Scores'
import { ago, outcome, span } from '@/lib/jobs'
import { fmtSize, fmtWhen } from '@/lib/storage'
import { nodeLink, workstationsLink } from '@/lib/dashLinks'
import { reasonsOf, runsWords } from '@/lib/tries'
import { MachineName } from '@/components/common/MachineName'
import { WriteToThem } from '@/components/ColdLetter'
import { offersLetter } from '@/lib/coldLetter'
import { ScrollBox } from '@/components/common/ScrollBox'

const WINDOWS = [30, 90]
const num = (v, digits = 0) =>
  v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits })
const pct = (v) => (v == null ? '—' : `${num(v)}%`)

const personLink = (user) => `/edu/trajectory?user=${encodeURIComponent(user)}`
const MEMBER_SORT = { now: (r) => (r.running || 0) + (r.pending || 0), gpu_hours: (r) => r.gpu_hours || null }

const raHelp = (username) => 'A research assistant sees the lab as its PI does: each member by ' + username + ' and their jobs ' +
  "(not the PI's own), and the lab's machines and storage. Only while they are one of the lab's " +
  'members: someone who leaves its group stops being one, with nothing to change here.'

// An administrator sees the Console as one of the lab's people (fix 60): its
// PI, on their lab; a member, on their Home (components/common/ViewAsButton).
// As its PI (fix 67): a leader who is an administrator or operator too is
// seen as a viewer who leads the lab; your own lab opens your PI view.
function PiViewAs({ lab, onError }) {
  const leaders = lab.leaders || []
  const [pick, setPick] = useState('')
  if (!mayViewAs() || !leaders.length) return null
  const me = (currentUser()?.username || '').toLowerCase()
  const go = (who) => (who.toLowerCase() === me ? startPiView() : startViewAs(who, '/lab?tab=members', { asPi: true }))
    .catch((e) => onError(`${who}: ${e.message}`))
  if (leaders.length === 1) {
    return (
      <button type="button" onClick={() => go(leaders[0])}
              title={leaders[0].toLowerCase() === me
                ? 'Your PI view: the Console as you see it as this lab\'s PI'
                : `See the Console as ${leaders[0]} sees it as its PI: read only, for half an hour`}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-accent">
        <Eye className="h-3.5 w-3.5" /> {leaders[0].toLowerCase() === me ? 'My PI view' : 'View as its PI'}
      </button>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs">
      <label className="sr-only" htmlFor={`pi-${lab.group}`}>Which of its leaders to view as</label>
      <select id={`pi-${lab.group}`} value={pick} onChange={(e) => setPick(e.target.value)}
              className="rounded-md border border-border bg-background px-2 py-1 font-mono">
        <option value="">View as a leader…</option>
        {leaders.map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
      <button type="button" disabled={!pick} onClick={() => go(pick)}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 hover:bg-accent disabled:opacity-50">
        <Eye className="h-3.5 w-3.5" /> View as
      </button>
    </span>
  )
}

// A member's details (fix 67), opened under their row: what needs a look,
// their jobs now, the window's figures and scores, their latest jobs, and
// their storage. Each part is asked for when it opens, and says when it is from.
function MemberDetail({ r, lab, days, onViewError }) {
  const name = r.user
  const enc = encodeURIComponent(name)
  const traj = useApi(`/edu/trajectory?user_name=${enc}&days=${days}`)
  const recent = useApi(`/edu/explain?user_name=${enc}&limit=5`)
  const p = traj.data?.person
  const mine = (lab.attention || []).filter((i) => i.user === name)
  const ref = useRef(null)
  useEffect(() => { ref.current?.scrollIntoView({ block: 'nearest' }) }, [])
  const box = 'rounded-md border border-border bg-muted/20 p-3 space-y-2'
  const h = 'text-xs font-semibold'
  return (
    <div ref={ref} className="space-y-3 py-3 font-sans scroll-mt-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className="font-mono text-sm font-semibold">{name}</span>
        {r.assistant && <RaBadge />}
        {/* Their page, whole since fix 121 (it was Over time and What would help) */}
        <Link to={personLink(name)} className="text-brand-400 hover:underline">How they're doing</Link>
        <Link to={`/edu/explain?${new URLSearchParams({ user_name: name })}`} className="text-brand-400 hover:underline">All their jobs</Link>
        <ViewAs user={name} admin={r.admin} to={r.leads ? '/lab?tab=members' : '/home'} onError={onViewError}>View as {name}</ViewAs>
      </div>

      {mine.length > 0 && (
        <ul className="space-y-1 rounded-md border border-orange-500/30 bg-orange-500/5 px-3 py-2 text-xs">
          {mine.map((i, n) => (
            <li key={`${i.kind}:${n}`}>
              {i.says}
              {(i.jobs || []).map((j) => (
                <Link key={`${j.site}:${j.job_id}`} to={jobLink(j)} className="ml-2 font-mono text-brand-400 hover:underline">{j.job_id}</Link>
              ))}
              {/* fix 138: staff write to them about their data unchanged for a year */}
              {offersLetter(i) && <WriteToThem person={name} className="ml-2 py-0.5" />}
            </li>
          ))}
        </ul>
      )}

      <div className="grid gap-3 lg:grid-cols-2">
        <div className={box}>
          <h4 className={h}>In the last {days} days</h4>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3">
            {[['Jobs', num(r.finished)], ['Core-hours', num(r.core_hours, 1)], ['CPU used', pct(r.cpu_used_pct)],
              ['Memory used', pct(r.memory_used_pct)], ['GPU-hours', r.gpu_hours ? num(r.gpu_hours, 1) : '—'],
              ['Median wait', r.wait_median_min == null ? '—' : `${num(r.wait_median_min)} min`]].map(([k, v]) => (
              <div key={k}><dt className="text-muted-foreground">{k}</dt><dd className="tabular-nums font-medium">{v}</dd></div>
            ))}
          </dl>
          {traj.loading && !traj.data ? (
            <p className="flex items-center text-xs text-muted-foreground"><Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" /> Scores…</p>
          ) : traj.error || traj.data?.detail ? (
            <p className="text-xs text-muted-foreground">Scores could not be loaded ({traj.data?.detail || traj.error}).</p>
          ) : !p || p.overall == null ? (
            <p className="text-xs text-muted-foreground">No measured job to score in the last {days} days.</p>
          ) : (
            <div className="space-y-1.5 border-t border-border/60 pt-2">
              <p className="flex flex-wrap items-baseline gap-x-2 text-xs">
                <span className="text-muted-foreground">Score</span>
                <span className="text-base"><Score value={p.overall} /></span>
                <span className="text-muted-foreground">over {plural(p.scored_jobs, 'measured job')}</span>
                {p.change != null && <span className="text-muted-foreground">change <Change value={p.change} /></span>}
                {p.weakest && <span className="text-muted-foreground">· to work on: {DIM_NAMES[p.weakest] || p.weakest}</span>}
              </p>
              {DIM_ORDER.filter((d) => p.dimensions?.[d] != null).map((d) => (
                <ScoreBar key={d} label={DIM_NAMES[d]} value={p.dimensions[d]} />
              ))}
            </div>
          )}
        </div>

        <div className={box}>
          <div className="space-y-1">
            <h4 className={h}>Latest jobs that ended</h4>
            {recent.loading && !recent.data ? (
              <p className="flex items-center text-xs text-muted-foreground"><Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" /> Jobs…</p>
            ) : recent.error || recent.data?.detail ? (
              <p className="text-xs text-destructive">Their jobs could not be loaded ({recent.data?.detail || recent.error}).</p>
            ) : !(recent.data?.jobs || []).length ? (
              <p className="text-xs text-muted-foreground">None.</p>
            ) : (
              <ul className="divide-y divide-border/50 text-xs">
                {recent.data.jobs.map((j) => {
                  const o = outcome(j)
                  return (
                    <li key={`${j.site}:${j.job_id}:${j.submit_time ?? ''}`} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 py-1">
                      <Link to={jobLink(j)} className="font-mono font-medium hover:underline">{j.job_id}</Link>
                      {j.job_name && <span className="max-w-[12rem] truncate text-muted-foreground">{j.job_name}</span>}
                      <span className="text-muted-foreground">{j.site}</span>
                      <Chip tone={o.tone}>{o.word}</Chip>
                      <span className="ml-auto text-muted-foreground">
                        {j.end_time && ago(j.end_time) ? `${ago(j.end_time)} ago` : ''}
                        {j.runtime_seconds ? ` · ran ${span(j.runtime_seconds / 60)}` : ''}
                        {j.avg_cpu_percent != null ? ` · CPU ${Math.round(j.avg_cpu_percent)}%` : ''}
                      </span>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      </div>

      <div className={box}>
        <JobsNow user={name} show={5} title="Running and waiting now" empty={`${name} has nothing running or waiting now.`} />
      </div>

      <div className={box}>
        <h4 className={h}>Storage</h4>
        <PersonStorage user={name} days={days} />
      </div>
    </div>
  )
}

// The lab's own machines at a glance (fix 68: João, "the my lab page should
// show that"): its workstations, its storage servers (a NAS too) and its
// condo nodes (report.toml's condo reports, nomad 1.17.9), each with how it
// is now and where its own page is.
const CONDITION = { up: 'text-emerald-600 dark:text-emerald-400', drained: 'text-amber-600 dark:text-amber-300',
                    down: 'text-red-600 dark:text-red-400', gone: 'text-muted-foreground line-through' }
// What a node that isn't up is, in words (not by colour alone).
const NOT_UP = { drained: 'drained', down: 'down', gone: 'no longer listed by Slurm' }

const STORAGE_SHOWN = 4

// Whether the lab's licensed programs run on its workstations (fix 141,
// nomad 1.59.0): a tiny job with each install on each, twice a day.
function LabTries({ tries }) {
  if (!tries?.length) return null
  return (
    <div className="min-w-0 rounded-md border border-border bg-muted/20 p-3 space-y-1.5 text-xs [overflow-wrap:anywhere]">
      <h4 className="font-semibold">Licensed programs on these machines</h4>
      <ul className="space-y-1">
        {tries.map((g) => {
          const reasons = reasonsOf(g)
          return (
            <li key={`${g.site}:${g.install}`}>
              <span className="font-medium">{g.label}</span>: {runsWords(g)}
              {reasons.map((r) => (
                <span key={`${r.verb}:${r.reason}`} className="block text-amber-700 dark:text-amber-300">
                  {r.verb} <span className="font-mono">{r.machines.join(', ')}</span>: {r.reason}
                </span>
              ))}
            </li>
          )
        })}
      </ul>
      <p className="text-muted-foreground">nomad tries each twice a day; Research Computing is told of each change.</p>
    </div>
  )
}

function LabMachines({ lab }) {
  const [allStorage, setAllStorage] = useState(false)
  const ws = lab.workstations || []
  const st = lab.storage || []
  const condos = lab.condos || []
  if (!ws.length && !st.length && !condos.length) return null
  const mine = Boolean(lab.as)                     // My lab (a PI or an assistant); else staff's Labs
  // min-w-0 and wrapping anywhere: a long export path stays in its box.
  const box = 'min-w-0 rounded-md border border-border bg-muted/20 p-3 space-y-1.5 text-xs [overflow-wrap:anywhere]'
  const online = ws.filter((w) => w.online).length
  const unread = ws.filter((w) => w.online == null).length      // no reading of it at all
  // A storage entry as the box names it: its server's name, and the export.
  const named = (x) => `${x.name && x.name !== x.server ? x.name : (x.server || x.entry)}${x.export ? `:${x.export}` : ''}`
  const byEntry = Object.fromEntries(st.map((x) => [x.entry, named(x)]))
  const shownSt = allStorage ? st : st.slice(0, STORAGE_SHOWN)
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {ws.length > 0 && (
        <div className={box}>
          <div className="flex items-baseline justify-between gap-2">
            <h4 className="font-semibold">Workstations</h4>
            <Link to={mine ? '/lab?tab=workstations' : workstationsLink({})} className="text-brand-400 hover:underline">
              {online} of {ws.length} online{unread ? ` (${unread} not read)` : ''}
            </Link>
          </div>
          <p className="leading-relaxed">
            {/* The separator outside the name, so the list wraps between names
                (fix 69: one unbreakable line ran across the other boxes). */}
            {ws.map((w, i) => (
              <Fragment key={w.name}>
                {i ? ', ' : ''}
                <span className={cn('whitespace-nowrap font-mono', w.online === false && 'text-amber-700 dark:text-amber-300')}
                      title={w.online === false ? `Not answering${w.last_online ? `; last online ${fmtWhen(w.last_online)}` : ''}` : undefined}>
                  <MachineName name={w.name} />
                  {w.online === false && <span className="font-sans"> (not answering)</span>}
                </span>
              </Fragment>
            ))}
          </p>
        </div>
      )}
      {st.length > 0 && (
        <div className={box}>
          <div className="flex items-baseline justify-between gap-2">
            <h4 className="font-semibold">Storage</h4>
            <Link to={mine ? '/lab?tab=storage' : '/diagnostics?tab=storage'} className="text-brand-400 hover:underline">
              who holds what
            </Link>
          </div>
          <ul className="space-y-1.5">
            {shownSt.map((x) => (
              <li key={x.entry} className="flex flex-wrap items-start justify-between gap-x-3">
                <span className="min-w-0">
                  <MachineName name={x.server || x.entry} labelClassName="font-mono" under shown={named(x)} />
                </span>
                <span className="tabular-nums text-muted-foreground">
                  {!x.measured ? 'not measured'
                    : <>
                        <span className={cn(x.used_pct >= 90 && 'font-medium text-red-600 dark:text-red-400')}>{Math.round(x.used_pct)}% used</span>
                        {`, ${fmtSize(x.free_bytes)} free`}
                        {(x.shares_free_with || []).length > 0 &&
                          ` (shared with ${x.shares_free_with.map((e) => byEntry[e] || e).join(', ')})`}
                        {x.stale ? ` (as of ${fmtWhen(x.as_of)})` : ''}
                      </>}
                </span>
              </li>
            ))}
          </ul>
          {st.length > STORAGE_SHOWN && (
            <button type="button" onClick={() => setAllStorage(!allStorage)} className="text-brand-400 hover:underline">
              {allStorage ? 'Fewer' : `${st.length - STORAGE_SHOWN} more`}
            </button>
          )}
        </div>
      )}
      {condos.map((c) => {
        const t = c.total || {}
        const where = c.cluster === 'this-cluster' ? 'condo nodes' : `condo nodes on ${c.cluster_label}`
        return (
          <div key={`${c.cluster}:${c.condo}`} className={box}>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="font-semibold">{c.label} <span className="font-normal text-muted-foreground">· {where}</span></h4>
              <span className="text-muted-foreground">partition <span className="font-mono">{c.partition}</span></span>
            </div>
            {!t.nodes ? (
              <p className="text-muted-foreground">
                No node of it in the cluster's latest reading{c.nodes_from === 'partition' ? ` (partition ${c.partition})` : ''}.
              </p>
            ) : (
              <>
                <p className="text-muted-foreground">
                  {plural(t.nodes, 'node')}, {(t.cores || 0).toLocaleString()} cores{t.gpus ? `, ${t.gpus} GPU${t.gpus === 1 ? '' : 's'}` : ''}
                  {t.memory_gb ? `, ${Math.round(t.memory_gb).toLocaleString()} GB` : ''}
                  {' · '}{t.up} up{t.drained ? `, ${t.drained} drained` : ''}{t.down ? `, ${t.down} down` : ''}
                  {t.gone ? `, ${t.gone} no longer listed by Slurm` : ''}
                  {t.not_read ? `, ${t.not_read} not read lately` : ''}
                </p>
                {t.cores_allocated != null && t.cores_up > 0 && (
                  <p>
                    {t.cores_allocated.toLocaleString()} of the {t.cores_up.toLocaleString()} cores on nodes that are up are
                    allocated to jobs now ({Math.round(t.cores_allocated_pct)}%; guests' jobs included)
                  </p>
                )}
                {c.stale && (
                  <p className="text-amber-700 dark:text-amber-300">
                    As the cluster last reported{c.as_of ? `, ${fmtWhen(c.as_of)}` : ''}: it isn't reporting now.
                  </p>
                )}
                <p className="leading-relaxed">
                  {(c.nodes || []).map((n, i) => (
                    <Fragment key={n.node}>
                      {i ? ', ' : ''}
                      <span className="whitespace-nowrap">
                        <Link to={nodeLink({ site: c.cluster === 'this-cluster' ? null : c.cluster, node: n.node })}
                              title={n.state || 'not read lately'}
                              className={cn('font-mono hover:underline', CONDITION[n.condition] || 'text-muted-foreground')}>
                          {n.node}
                        </Link>
                        {NOT_UP[n.condition] && <span className="text-muted-foreground"> ({NOT_UP[n.condition]})</span>}
                      </span>
                    </Fragment>
                  ))}
                </p>
              </>
            )}
          </div>
        )
      })}
      <LabTries tries={lab.license_tries} />
    </div>
  )
}

// A member's NetID, opening their details (fix 67).
function MemberName({ r, open, onToggle }) {
  return (
    <button type="button" onClick={onToggle} aria-expanded={open}
            title={open ? `Close ${r.user}'s details` : `${r.user}'s jobs, scores and storage`}
            className="inline-flex items-center gap-1 font-mono hover:underline">
      <ChevronDown className={cn('h-3 w-3 shrink-0 text-muted-foreground transition-transform', open && 'rotate-180')} aria-hidden="true" />
      {r.user}
    </button>
  )
}

function RaBadge() {
  return (
    <span title="Research assistant of this lab"
          className="ml-1.5 rounded bg-brand-500/15 px-1 py-px font-sans text-[12px] font-medium text-brand-500">
      RA
    </span>
  )
}

// Who is a research assistant of the lab, and (for its PI and administrators)
// changing it. Kept in nomad.toml by nomad's own code.
function Assistants({ lab, onChanged }) {
  const w = useWords()
  const [busy, setBusy] = useState(false)
  const [pick, setPick] = useState('')
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(null)
  const current = lab.assistants || []
  const lapsed = lab.assistants_lapsed || []
  const may = Boolean(lab.can_set_assistants)
  const viewing = Boolean(viewingAs())
  if (!lab.assistants_supported || (!may && !current.length)) return null
  const me = (currentUser()?.username || '').toLowerCase()
  const listed = new Set(current.map((n) => n.toLowerCase()))
  const candidates = (lab.each || []).filter((r) => !r.leads).map((r) => r.user)
    .filter((u) => u && u.toLowerCase() !== me && !listed.has(u.toLowerCase())).sort()

  const change = async (netid, assistant) => {
    if (assistant && !window.confirm(
      `${netid} will see ${lab.name} as its PI does: each member's jobs (not the PI's own), and ` +
      "the lab's machines and storage, while they are one of its members. Make them a research " +
      'assistant?')) return
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      const res = await fetch('/api/v1/lab/assistant', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ group: lab.group, netid, assistant }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
      setPick('')
      setSaved(data.status === 'unchanged' ? 'Nothing to change.'
        : `${netid} ${assistant ? 'is now a research assistant' : 'is no longer a research assistant'}` +
          (data.backup ? ` (nomad.toml; backup ${data.backup.split('/').pop()})` : ''))
      forgetAnswers()
      await onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-md border border-border/70 bg-muted/30 px-3 py-2 text-xs space-y-1.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="inline-flex items-center gap-1 font-medium">
          Research assistants
          <InfoTip label="What a research assistant is">{raHelp(w.username)}</InfoTip>
        </span>
        {current.length ? current.map((n) => (
          <span key={n} className="inline-flex items-center gap-1 rounded border border-border bg-card px-1.5 py-0.5 font-mono">
            {n}
            {may && (
              <button type="button" aria-label={`${n} is no longer a research assistant`}
                      disabled={busy || viewing} title={viewing ? READ_ONLY : 'No longer a research assistant'}
                      onClick={() => change(n, false)}
                      className="text-muted-foreground hover:text-destructive disabled:opacity-50">
                <X className="h-3 w-3" />
              </button>
            )}
          </span>
        )) : <span className="text-muted-foreground">none</span>}
      </div>
      {may && lapsed.length > 0 && (
        <p className="text-muted-foreground">
          No longer in the lab, so it doesn't apply:{' '}
          {lapsed.map((n, i) => (
            <span key={n}>{i ? ', ' : ''}<span className="font-mono">{n}</span>{' '}
              <button type="button" disabled={busy || viewing} title={viewing ? READ_ONLY : undefined}
                      onClick={() => change(n, false)}
                      className="text-brand-400 hover:underline disabled:opacity-50">remove</button>
            </span>
          ))}
        </p>
      )}
      {may && candidates.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor={`ra-${lab.group}`}>A member to make a research assistant</label>
          <select id={`ra-${lab.group}`} value={pick} onChange={(e) => setPick(e.target.value)}
                  disabled={busy || viewing}
                  className="rounded-md border border-border bg-background px-2 py-1 font-mono">
            <option value="">A member…</option>
            {candidates.map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
          <button type="button" disabled={!pick || busy || viewing} title={viewing ? READ_ONLY : undefined}
                  onClick={() => change(pick, true)}
                  className="rounded-md border border-border px-2.5 py-1 hover:bg-accent disabled:opacity-50">
            {busy ? 'Saving…' : 'Make research assistant'}
          </button>
        </div>
      )}
      {saved && <p className="text-muted-foreground">{saved}</p>}
      {error && <p className="text-destructive">{error}</p>}
    </div>
  )
}

// What needs the PI's attention now (fix 64; nomad 1.17.6's facts): whom to
// help and with what, most pressing first, each with its jobs or where its
// data is. Shown when nomad gives it (each member by name). An empty list
// says the checks found nothing, which isn't the same as all being well.
const ACT = new Set(['waiting', 'out_of_memory', 'timeout', 'failing', 'quota'])
const STORAGE = new Set(['quota', 'data'])

function Attention({ items, as, days, unchecked }) {
  const [all, setAll] = useState(false)
  if (!Array.isArray(items)) return null
  const d = Number(days) || 7
  // A check that couldn't be made just now (the storage readings, a busy database).
  const missed = (unchecked || []).includes('storage')
    ? "Who holds the lab's data couldn't be read just now." : null
  const tip = (
    <InfoTip label="What is listed here">
      From the last {d === 1 ? 'day' : `${d} days`}, what is waiting now and the latest storage readings: a
      member's jobs waiting for something that won't change by itself (a hold, a job they depend on that
      can never run, a request beyond a limit), jobs that ran out of memory or hit their time limit, a
      member whose jobs mostly failed, someone near a quota, the lab's storage filling, the lab's biggest
      holders of data, where it is and how much hasn't changed in a year, members whose data grew fast,
      jobs that held far more CPU or
      memory than they used, and lab workstations that stopped answering. Only what nomad measures can
      be checked; the limits are nomad.toml's.
      {as === 'pi' && ' Your own jobs and data are on your Home and My storage.'}
      {as === 'assistant' && " Your own jobs and data are on your Home and My storage; the lab's leaders' aren't listed."}
    </InfoTip>
  )
  if (!items.length) {
    return (
      <p className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
        Needs attention: none of its checks found anything{missed ? '' : '.'} {missed && `(${missed})`} {tip}
      </p>
    )
  }
  const folded = attentionShown(items)
  const shown = all ? items : folded.shown
  return (
    // Plain, its colour on its left edge (the page rules: a tinted box reads as an alarm).
    <div className="rounded-md border border-border border-l-4 border-l-orange-500 bg-card px-3 py-2 text-sm space-y-1.5">
      <div className="flex items-center gap-1 text-sm font-semibold">
        Needs attention
        {tip}
      </div>
      <ul className="space-y-1">
        {shown.map((i, n) => (
          <li key={`${i.kind}:${i.user ?? ''}:${n}`} className="flex items-baseline gap-2">
            <span className={cn('inline-block h-1.5 w-1.5 shrink-0 translate-y-[-2px] rounded-full',
                                ACT.has(i.kind) ? 'bg-orange-500' : i.kind === 'data' ? 'bg-brand-400' : 'bg-amber-400')}
                  aria-hidden="true" />
            <span className="min-w-0">
              {i.says}
              {(i.jobs || []).map((j) => (
                <Link key={`${j.site}:${j.job_id}`} to={jobLink(j)}
                      className="ml-2 whitespace-nowrap font-mono text-xs text-brand-400 hover:underline">
                  {j.job_id}
                </Link>
              ))}
              {STORAGE.has(i.kind) ? (
                <Link to={as ? '/lab?tab=storage' : '/diagnostics?tab=storage'}
                      className="ml-2 whitespace-nowrap text-xs text-brand-400 hover:underline">
                  {as ? "the lab's storage" : 'Storage'}
                </Link>
              ) : i.user && (
                <Link to={personLink(i.user)} className="ml-2 whitespace-nowrap text-xs text-brand-400 hover:underline">
                  {i.user} over time
                </Link>
              )}
            </span>
          </li>
        ))}
      </ul>
      {missed && <p className="text-xs text-muted-foreground">{missed}</p>}
      {folded.rest > 0 && (
        <button type="button" onClick={() => setAll(!all)} className="text-xs text-brand-400 hover:underline">
          {all ? 'Fewer' : `${folded.rest} more`}
        </button>
      )}
    </div>
  )
}

// Where the lab's jobs ran, against everyone else's (fix 83): staff open it
// here, under the lab's card (worked out when opened); a PI and a research
// assistant have it as My lab > Cluster use.
function ClusterUse({ lab }) {
  const [open, setOpen] = useState(false)
  if (!isStaff()) {
    return (
      <p className="text-xs text-muted-foreground">
        <Link to="/lab?tab=clusters" className="text-brand-400 hover:underline">Cluster use</Link>: where the
        lab's jobs ran, its own condo and the shared nodes, against everyone else's, and who waited.
      </p>
    )
  }
  return (
    <details className="rounded-md border border-border px-3 py-2" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer text-sm text-muted-foreground">Cluster use: where its jobs ran, and who waited</summary>
      {open && <div className="mt-3"><LabShare group={lab.group} embedded /></div>}
    </details>
  )
}

function Lab({ lab, days, onChanged, check = false }) {
  const w = useWords()
  const each = lab.each
  const m = lab.members || {}
  const [viewError, setViewError] = useState(null)
  // Members with no jobs in the window and none now are named at the end
  // instead of as rows of zeros (fix 55, as for groups and labs).
  const { active, idle } = membersByActivity(each)
  // The member whose details are open (fix 67): one at a time.
  const [opened, setOpened] = useState(null)
  const toggle = (u) => setOpened(opened === u ? null : u)
  const openIdle = idle.find((r) => r.user === opened)
  // Whether the idle members' list is open: as the person left it.
  const [idleShown, setIdleShown] = useState(false)
  // Sorted by a column (fix 66): most jobs first to begin with (membersByActivity's
  // order, ties by core-hours then NetID, which the sort keeps), marked on its header.
  const [sort, setSort] = useState({ key: 'finished', dir: 'desc' })
  const sorting = { sort, onSort: (col, first) => setSort(nextSort(sort, col, first)), className: 'pb-1 pr-3' }
  return (
    <div className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h3 className="text-base font-semibold">
            {lab.name}
            {lab.name !== lab.group && <span className="ml-2 font-mono text-xs text-muted-foreground">{lab.group}</span>}
          </h3>
          <PiViewAs lab={lab} onError={setViewError} />
        </div>
        <p className="text-xs text-muted-foreground">
          {lab.as === 'assistant' ? 'You are its research assistant · ' : ''}
          {m.current != null ? `${num(m.current)} member${m.current === 1 ? '' : 's'}` : ''}
          {m.ran_jobs != null ? `, ${num(m.ran_jobs)} ran jobs in the last ${days} days` : ''}
          {m.listed_without_account ? `; ${num(m.listed_without_account)} listed without an account` : ''}
        </p>
      </div>
      {viewError && <p className="text-xs text-destructive">{viewError}</p>}
      {/* Each term, who is still in the lab (fix 89): its PI's, on My lab. */}
      {check && lab.as !== 'assistant' && <LabCheck group={lab.group} />}
      {/* Its PI asks Research Computing for accounts (fix 102). */}
      {check && lab.as !== 'assistant' && <LabAccounts group={lab.group} />}
      <Attention items={lab.attention} as={lab.as} days={lab.attention_days} unchecked={lab.attention_unchecked} />
      <LabMachines lab={lab} />
      <ClusterUse lab={lab} />
      <Assistants lab={lab} onChanged={onChanged} />
      {!each ? (
        <p className="text-sm text-muted-foreground">
          Each member's row needs nomad 1.14.8 where the Console runs; the lab's totals are on Trajectory.
        </p>
      ) : !each.length ? (
        <p className="text-sm text-muted-foreground">No members found for this lab in the groups nomad collects.</p>
      ) : !active.length ? (
        <div>
          <p className="text-sm leading-relaxed">
            <span className="text-muted-foreground">No member finished a job in the last {days} days or has one now: </span>
            {idle.map((r, i) => (
              <span key={r.user}>{i ? ', ' : ''}<MemberName r={r} open={opened === r.user} onToggle={() => toggle(r.user)} />{r.assistant && <RaBadge />}<ViewAs user={r.user} admin={r.admin} to={r.leads ? '/lab?tab=members' : '/home'} onError={setViewError} /></span>
            ))}
          </p>
          {openIdle && <MemberDetail key={openIdle.user} r={openIdle} lab={lab} days={days} onViewError={setViewError} />}
        </div>
      ) : (
        <>
        {/* A lab of many: its members in a box about 12 rows tall that scrolls
            inside (the page rules); with one member open, all of them. */}
        <ScrollBox label={`${lab.name || 'The lab'}'s members`} rowRem={1.9} open={active.some((r) => r.user === opened)}>
          <table className="w-full text-xs">
            <thead className="text-muted-foreground">
              <tr>
                <SortTh col="user" first="asc" {...sorting}>{cap(w.username)}</SortTh>
                <SortTh col="finished" right {...sorting} help={`Jobs that finished in the last ${days} days, on any cluster.`}>Jobs</SortTh>
                <SortTh col="core_hours" right {...sorting} help="Cores held for the jobs (what Slurm allocated) times the hours they ran.">Core-hours</SortTh>
                <SortTh col="cpu_used_pct" right {...sorting} help="Of the cores held, the share the jobs kept busy, over the jobs NØMAÐ measured.">CPU used</SortTh>
                <SortTh col="memory_used_pct" right {...sorting} help="Of the memory the jobs asked for, the share their peak used, over the jobs NØMAÐ measured.">Memory used</SortTh>
                <SortTh col="gpu_hours" right {...sorting} help="GPUs held for the jobs times the hours they ran.">GPU-hours</SortTh>
                <SortTh col="wait_median_min" right {...sorting} help="Half the jobs started sooner than this after they could start.">Median wait</SortTh>
                <SortTh col="now" right {...sorting} help="Jobs running and waiting now, at the sites still reporting.">Now</SortTh>
              </tr>
            </thead>
            <tbody>
              {(sort ? sortRows(active, sort.key, sort.dir, MEMBER_SORT) : active).map((r) => (
                <Fragment key={r.user}>
                <tr className={cn('border-t border-border/50', opened === r.user && 'bg-muted/30')}>
                  <td className="py-1 pr-3 font-mono">
                    <MemberName r={r} open={opened === r.user} onToggle={() => toggle(r.user)} />
                    {r.assistant && <RaBadge />}
                    <ViewAs user={r.user} admin={r.admin} to={r.leads ? '/lab?tab=members' : '/home'} onError={setViewError} />
                  </td>
                  <td className="py-1 pr-3 text-right tabular-nums">{num(r.finished)}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{num(r.core_hours, 1)}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{pct(r.cpu_used_pct)}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{pct(r.memory_used_pct)}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{r.gpu_hours ? num(r.gpu_hours, 1) : '—'}</td>
                  <td className="py-1 pr-3 text-right tabular-nums">{r.wait_median_min == null ? '—' : `${num(r.wait_median_min)} min`}</td>
                  <td className="py-1 text-right tabular-nums">
                    {r.running || r.pending ? `${num(r.running)} running, ${num(r.pending)} waiting` : '—'}
                  </td>
                </tr>
                {opened === r.user && (
                  <tr className="border-t border-border/50">
                    <td colSpan={8} className="px-1"><MemberDetail r={r} lab={lab} days={days} onViewError={setViewError} /></td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </ScrollBox>
        {idle.length > 0 && (
          <details className="text-xs" open={idleShown} onToggle={(e) => setIdleShown(e.currentTarget.open)}>
            <summary className="cursor-pointer text-muted-foreground">
              {idle.length} {idle.length === 1 ? 'member' : 'members'} with no jobs in the last {days} days and none now
            </summary>
            <p className="mt-1.5 leading-relaxed">
              {idle.map((r, i) => (
                <span key={r.user}>{i ? ', ' : ''}<MemberName r={r} open={opened === r.user} onToggle={() => toggle(r.user)} />{r.assistant && <RaBadge />}<ViewAs user={r.user} admin={r.admin} to={r.leads ? '/lab?tab=members' : '/home'} onError={setViewError} /></span>
              ))}
            </p>
            {openIdle && <MemberDetail key={openIdle.user} r={openIdle} lab={lab} days={days} onViewError={setViewError} />}
          </details>
        )}
        </>
      )}
    </div>
  )
}

// fold: the labs with no jobs in the window named at the end instead of
// drawn as cards (fix 53, as on Groups): staff's Diagnostics > Labs, where
// every lab nomad.toml names is listed. A PI's own labs are all shown.
export function LabMembers({ fold = false }) {
  const w = useWords()
  const [days, setDays] = useState(30)
  const { data, loading, error, refetch } = useApi(`/v1/lab?days=${days}`)
  // ?lab=GROUP (staff, from Search; fix 54): that lab alone.
  const [params, setParams] = useSearchParams()
  const only = fold ? params.get('lab') : null
  const every = data?.labs || []
  const labs = only ? every.filter((l) => l.group === only) : every
  const showAll = () => {
    const next = new URLSearchParams(params)
    next.delete('lab')
    setParams(next, { replace: true })
  }
  const folded = fold && !only ? labsByActivity(labs) : { active: labs, idle: [], needsOnly: 0 }
  // Staff's Labs (fix 68): by name to begin with; the idle ones always by name.
  const labSort = LAB_SORTS.some((x) => x.key === params.get('sort')) ? params.get('sort') : 'name'
  const setLabSort = (k) => {
    const next = new URLSearchParams(params)
    if (k === 'name') next.delete('sort'); else next.set('sort', k)
    setParams(next, { replace: true })
  }
  const active = fold && !only ? sortLabs(folded.active, labSort) : folded.active
  const idle = sortLabs(folded.idle, 'name')
  const needsOnly = folded.needsOnly || 0
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Users className="h-5 w-5 text-brand-500" />
          <h2 className="text-lg font-semibold">Members</h2>
          <InfoTip label="What this shows">
            Each member of the lab by {w.username}: the jobs they finished on the clusters in the last {days} days,
            what those jobs held and used, how long they waited, and what they have running now. Someone in
            two labs is in both.
          </InfoTip>
        </div>
        <div className="flex rounded-md border border-border overflow-hidden text-xs">
          {WINDOWS.map((d) => (
            <button key={d} onClick={() => setDays(d)}
                    className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', d === days
                      ? 'bg-brand-500/20 text-foreground font-medium' : 'text-muted-foreground hover:text-foreground')}>
              {d} days
            </button>
          ))}
        </div>
      </div>
      {loading && !data && (
        <div className="flex items-center text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin mr-2" /> Loading...</div>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data && !every.length && (
        <p className="text-sm text-muted-foreground">
          NØMAÐ finds no lab by its rules: the labs nomad.toml names, groups named for a faculty member's
          {w.username}, and the groups the workstation collectors tag machines with.
        </p>
      )}
      {only && data && (
        <p className="text-sm text-muted-foreground -mt-2">
          {labs.length ? 'One lab, as searched for. ' : `No lab ${only} by nomad's rules. `}
          <button type="button" onClick={showAll} className="text-brand-400 hover:underline">Show every lab</button>
        </p>
      )}
      {fold && !only && labs.length > 0 && (
        <div className="-mt-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {active.length - needsOnly} of {labs.length} labs ran jobs in the last {days} days or have jobs now
            {needsOnly > 0 && `; ${needsOnly} more ${needsOnly === 1 ? 'needs' : 'need'} attention`}.
          </p>
          <span className="flex items-center gap-2">
            <label className="text-xs text-muted-foreground" htmlFor="labs-sort">Sort</label>
            <select id="labs-sort" value={labSort} onChange={(e) => setLabSort(e.target.value)}
                    className="rounded-md border border-border bg-background px-2 py-1 text-xs">
              {LAB_SORTS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </span>
        </div>
      )}
      {active.map((lab) => <Lab key={lab.group} lab={lab} days={days} onChanged={refetch} check={!fold} />)}
      {idle.length > 0 && (
        <details className="rounded-lg border border-border bg-card px-4 py-3">
          <summary className="cursor-pointer text-sm text-muted-foreground">
            {idle.length} {idle.length === 1 ? 'lab' : 'labs'} with no jobs in the last {days} days
          </summary>
          <p className="mt-2 text-sm leading-relaxed">
            {idle.map((l) => {
              const n = l.members?.current
              return `${l.name}${n != null ? ` (${n} member${n === 1 ? '' : 's'})` : ''}`
            }).join(', ')}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            No member finished a job on any cluster in the window, and none has one running or waiting now.
          </p>
        </details>
      )}
    </section>
  )
}

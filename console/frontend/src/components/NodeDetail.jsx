// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// One compute node: its size and allocation now, the jobs running on it and
// their owners, the last jobs that ended there, and the last day in figures.
// Each job opens below its row, each person in Trajectory. Used by the
// Nodes page (click a node) and by Diagnostics → Nodes. The same for everyone
// (fix 120): someone who isn't staff gets their own (and their lab's) jobs by
// name; other people's running ones as Slurm's squeue shows anyone (fix 123:
// the job, person and name, not links; unnamed on a cluster whose queue
// hides them) and their ended ones as "another person's". Administrators
// can drain it or resume it in Slurm (fix 85). Beside what Slurm allocated,
// what is in use: on the node, and for each running job, what it uses of what
// it asked (fix 111). A job opens below its row (1.87.3), as on My jobs: one's
// own whole; someone else's running one as the queue shows it (lib/nodeJobs).
import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowRight, ChevronRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { NodeActions } from '@/components/NodeActions'
import { isAdmin, viewingAs } from '@/lib/session'
import { liveFit, TONE } from '@/lib/fit'
import { USE_HELP, coresLine, memoryLine } from '@/lib/nodeUse'
import { stateWord } from '@/lib/jobs'
import { QUEUE_NOTE, opensAs, queueFacts, rowKey } from '@/lib/nodeJobs'
import { InlineDetail } from '@/hooks/useWide'
import { JobDetail } from '@/pages/EduExplainPage'

const when = (t) => {
  if (!t) return '—'
  const d = new Date(String(t).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? String(t) : d.toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

const duration = (s) => {
  if (s == null) return '—'
  const h = s / 3600
  if (h >= 48) return `${Math.round(h / 24)} days`
  if (h >= 1) return `${Math.floor(h)}h ${Math.round((s % 3600) / 60)}m`
  return `${Math.max(0, Math.round(s / 60))}m`
}

const since = (t) => {
  const d = t ? new Date(String(t).replace(' ', 'T')) : null
  return d && !Number.isNaN(d.getTime()) ? (Date.now() - d.getTime()) / 1000 : null
}

const gb = (mb) => (mb == null ? '—' : mb >= 1024 ? `${Math.round(mb / 1024)} GB` : `${mb} MB`)

function gpus(gres) {
  // "gpu:a40:8(S:0-1)" -> "8 × a40"; several kinds joined.
  if (!gres || !/gpu/i.test(gres)) return null
  return String(gres).split(',').filter((g) => /gpu/i.test(g)).map((g) => {
    const parts = g.replace(/\(.*\)/, '').split(':')
    const n = parts[parts.length - 1]
    return parts.length > 2 ? `${n} × ${parts[1]}` : `${n} GPU`
  }).join(', ')
}

function StateBadge({ state, healthy }) {
  const s = (state || '').toUpperCase()
  const bad = healthy === 0 || healthy === false || /DOWN|DRAIN|FAIL|NOT_RESPOND/.test(s)
  const busy = /ALLOC|MIX/.test(s)
  return (
    <span className={cn('text-xs font-medium px-2 py-0.5 rounded-full',
      bad ? 'bg-red-500/20 text-red-400' : busy ? 'bg-brand-500/20 text-brand-400' : 'bg-emerald-500/20 text-emerald-400')}>
      {state || 'unknown'}
    </span>
  )
}

function Stat({ label, value, sub, help }) {
  return (
    <div className="rounded-md border border-border p-2.5">
      <div className="flex items-center gap-1 text-[12px] uppercase tracking-wider text-muted-foreground">
        {label}{help && <InfoTip label={`What ${label} means`}>{help}</InfoTip>}
      </div>
      <div className="text-base font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-[12px] text-muted-foreground">{sub}</div>}
    </div>
  )
}

// Under what a job asked for, what it uses (fix 111): "48.1 of 52 busy",
// "12 of 350 GB held"; a dash when its site doesn't read running jobs.
function Use({ part, word }) {
  if (!part) {
    return <div className="text-[12px] text-muted-foreground" title="Not read: this site's nomad doesn't read running jobs (job_live), or hasn't yet">use not read</div>
  }
  return (
    <div className={cn('text-[12px]', TONE[part.tone] || 'text-muted-foreground')} title={part.title}>
      {part.text} {word}
    </div>
  )
}

const jobLink = (j) => `/edu/explain?job=${encodeURIComponent(j.job_id)}${j.site ? `&site=${encodeURIComponent(j.site)}` : ''}` +
  (j.submit_time ? `&submit=${encodeURIComponent(j.submit_time)}` : '')
const personLink = (u) => `/edu/trajectory?user=${encodeURIComponent(u)}`

// Someone else's running job: what Slurm's queue shows of it, and nothing more.
function QueueJob({ j }) {
  const facts = queueFacts(j)
  return (
    <div className="space-y-2 text-xs">
      {facts.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {facts.map(([label, words]) => (
            <Fragment key={label}>
              <dt className="text-muted-foreground">{label}</dt>
              <dd>{words}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      <p className="text-muted-foreground">{QUEUE_NOTE}</p>
    </div>
  )
}

// What opens below a job's row: its details, or what the queue shows.
function Opened({ j, as, site, cols }) {
  return (
    <tr className="border-b border-border last:border-0">
      <td colSpan={cols} className="p-0 [overflow-wrap:anywhere]">
        <InlineDetail>
          {as === 'queue' ? <QueueJob j={j} /> : (
            <>
              <JobDetail jobId={j.job_id} site={j.site || site} submit={j.submit_time} />
              <Link to={jobLink({ ...j, site: j.site || site })} className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
                Open on its own page <ArrowRight className="h-3 w-3" />
              </Link>
            </>
          )}
        </InlineDetail>
      </td>
    </tr>
  )
}

// A row that opens: clicked anywhere but a link, or its button (the keyboard's way).
function useOpen() {
  const [open, setOpen] = useState(null)
  const toggle = (key) => setOpen((o) => (o === key ? null : key))
  const onRow = (key) => (e) => {
    if (e.target.closest('a, button')) return
    if (String(window.getSelection?.() || '').trim()) return
    toggle(key)
  }
  return { open, toggle, onRow }
}

function Chevron({ open }) {
  return <ChevronRight className={cn('h-3.5 w-3.5 text-muted-foreground transition-transform', open && 'rotate-90')} aria-hidden="true" />
}

export function NodeDetail({ diag, showDiagnosticsLink = false }) {
  const { open, toggle, onRow } = useOpen()
  if (!diag) return null
  const n = diag.node || {}
  const running = diag.running_jobs || []
  const recent = (diag.recent_jobs || []).filter((j) => (j.state || '').toUpperCase() !== 'RUNNING')
  const people = {}
  for (const j of running) {
    if (j.other) continue
    const p = (people[j.user_name] ||= { user: j.user_name, jobs: 0, cpus: 0 })
    p.jobs += 1
    p.cpus += j.req_cpus || 0
  }
  // How many people, counted by the server where others aren't named.
  const peopleCount = diag.running_people ?? Object.keys(people).length
  const res = diag.resource_history || {}
  const fails = diag.failure_summary || {}
  const g = gpus(n.gres)
  // nomad's diagnosis always says something; "no obvious issues" (low) is
  // left out here, the rest shown.
  const causes = (diag.potential_causes || []).filter((c) => (c.severity || c.confidence || 'low') !== 'low')
  const site = n.source_site || running[0]?.site || null
  // nomad's next steps for those causes, with the node's name filled in.
  const checks = causes.length ? (diag.recommendations || []).map((r) => String(r).split('<node>').join(diag.node_name)) : []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <StateBadge state={diag.current_state || n.state} healthy={n.is_healthy} />
          {n.partitions && <span className="text-xs text-muted-foreground">{n.partitions}</span>}
        </div>
        <span className="text-xs text-muted-foreground">
          {diag.age_hours != null && diag.age_hours > 2
            ? <span className="text-amber-400">last reading {Math.round(diag.age_hours)} h ago</span>
            : <>as of {when(diag.last_seen)}</>}
        </span>
      </div>

      {diag.drain_reason && (
        <div className="flex items-start gap-2 rounded-md border border-red-500/30 bg-red-500/10 p-2.5 text-xs">
          <AlertTriangle className="h-3.5 w-3.5 text-red-400 mt-0.5 shrink-0" />
          <span>{diag.drain_reason}</span>
        </div>
      )}

      {isAdmin() && !viewingAs() && (
        <NodeActions site={site} node={diag.node_name} state={diag.current_state || n.state} />
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <Stat label="Cores" value={n.cpus_total ?? '—'} sub={coresLine(n)} />
        <Stat label="Memory" value={gb(n.memory_total_mb)} sub={memoryLine(n)} />
        {/* What load counts, in the node's cores (fix 123) */}
        <Stat label="Load" value={n.cpu_load != null ? Number(n.cpu_load).toFixed(1) : '—'}
              sub={[n.cpu_load != null && n.cpus_total ? `of ${n.cpus_total} cores` : null,
                    res.avg_cpu_load != null && res.samples ? `${res.avg_cpu_load.toFixed(1)} on average, 24 h` : null]
                .filter(Boolean).join(' · ') || null}
              help={'How many processes were running or waiting for a core, averaged over the last minute ' +
                    '(the node\u2019s load average, as Slurm reports it). It has no unit but is counted in cores: ' +
                    'about one per core kept busy, so a load near the number of cores is a full node, and more ' +
                    'than that means processes wait their turn. On the timeline it is shown as a share of the cores.'} />
        <Stat label="GPUs" value={g || 'none'} />
      </div>

      <div>
        <h4 className="text-sm font-semibold mb-1.5 flex items-center gap-1.5">
          Running now
          <span className="font-normal text-muted-foreground">
            {running.length} {running.length === 1 ? 'job' : 'jobs'}
            {peopleCount > 0 && `, ${peopleCount} ${peopleCount === 1 ? 'person' : 'people'}`}
          </span>
          <InfoTip label="Where the running jobs come from">
            Jobs Slurm reported running on this node at the last collection (every few minutes;
            the hub syncs every 20). A job spread over several nodes is listed on each, with
            its node count. Cores and memory: what the job asked for, for all its nodes, and
            under it what it uses: cores busy since nomad's last reading and the most memory it
            has held, from Slurm's sstat at its site (where the site reads it; amber when it
            uses under half its cores, or under a quarter of its memory, after half an hour;
            red near all it asked). {USE_HELP}
          </InfoTip>
        </h4>
        {running.length === 0 ? (
          <p className="text-xs text-muted-foreground">Nothing running here at the last reading.</p>
        ) : (
          <div className="rounded-md border border-border overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-border bg-muted/50 text-muted-foreground">
                  <th className="text-left font-medium px-2.5 py-1.5">Job</th>
                  <th className="text-left font-medium px-2.5 py-1.5">Person</th>
                  <th className="text-left font-medium px-2.5 py-1.5">Name</th>
                  <th className="text-right font-medium px-2.5 py-1.5">Cores</th>
                  <th className="text-right font-medium px-2.5 py-1.5">Memory</th>
                  <th className="text-right font-medium px-2.5 py-1.5">Running for</th>
                  <th className="px-1.5 py-1.5"><span className="sr-only">Details</span></th>
                </tr>
              </thead>
              <tbody>
                {running.map((j, i) => {
                  const f = j.other ? null : liveFit(j.live, j)
                  const key = rowKey(j, i)
                  const as = opensAs(j)
                  const isOpen = open === key
                  const opener = (label, cls) => (
                    <button type="button" onClick={() => toggle(key)} aria-expanded={isOpen}
                            className={cn('text-left hover:text-brand-400', cls)}>{label}</button>
                  )
                  return (
                  <Fragment key={key}>
                  <tr onClick={as ? onRow(key) : undefined} aria-expanded={as ? isOpen : undefined}
                      className={cn('border-b border-border last:border-0 align-top', as && 'cursor-pointer',
                                    isOpen ? 'bg-brand-500/10' : as && 'hover:bg-muted/30')}>
                    {j.other && j.user_name ? (<>
                      {/* As squeue shows anyone (fix 123): not links, their pages are theirs */}
                      <td className="px-2.5 py-1.5 font-mono text-muted-foreground">{opener(j.job_id, 'font-mono')}</td>
                      <td className="px-2.5 py-1.5 text-muted-foreground">{j.user_name}</td>
                      <td className="px-2.5 py-1.5 truncate max-w-[160px] text-muted-foreground" title={j.job_name}>{j.job_name}</td>
                    </>) : j.other ? (
                      <td colSpan={3} className="px-2.5 py-1.5 text-muted-foreground">{opener('Another person\u2019s job')}</td>
                    ) : (<>
                    <td className="px-2.5 py-1.5 font-mono">{opener(j.job_id, 'font-mono')}</td>
                    <td className="px-2.5 py-1.5">
                      <Link to={personLink(j.user_name)} className="hover:text-brand-400">{j.user_name}</Link>
                    </td>
                    <td className="px-2.5 py-1.5 truncate max-w-[160px]" title={j.job_name}>{j.job_name}</td>
                    </>)}
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {j.req_cpus ?? '—'}{j.req_gpus ? ` + ${j.req_gpus} GPU` : ''}
                      {j.nodes > 1 && <span className="text-muted-foreground"> on {j.nodes} nodes</span>}
                      {!j.other && <Use part={f?.cores} word="busy" />}
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {gb(j.req_mem_mb)}
                      {!j.other && <Use part={f?.mem} word="held" />}
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {duration(since(j.start_time))}
                      {j.req_time_seconds ? <span className="text-muted-foreground"> of {duration(j.req_time_seconds)}</span> : null}
                    </td>
                    <td className="px-1.5 py-1.5">{as && <Chevron open={isOpen} />}</td>
                  </tr>
                  {isOpen && <Opened j={j} as={as} site={site} cols={7} />}
                  </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {recent.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold mb-1.5">
            Last jobs that ended here
            {fails.total_jobs > 0 && (
              <span className="ml-2 font-normal text-muted-foreground">
                {fails.failed_jobs} of {fails.total_jobs} did not complete
              </span>
            )}
          </h4>
          <div className="rounded-md border border-border overflow-x-auto">
            <table className="w-full text-xs">
              <tbody>
                {recent.slice(0, 10).map((j, i) => {
                  const key = rowKey(j, i, true)
                  const as = opensAs(j, { ended: true })
                  const isOpen = open === key
                  return (
                  <Fragment key={key}>
                  <tr onClick={as ? onRow(key) : undefined} aria-expanded={as ? isOpen : undefined}
                      className={cn('border-b border-border last:border-0', as && 'cursor-pointer',
                                    isOpen ? 'bg-brand-500/10' : as && 'hover:bg-muted/30')}>
                    {j.other ? (
                      <td colSpan={2} className="px-2.5 py-1.5 text-muted-foreground">Another person&apos;s job</td>
                    ) : (<>
                    <td className="px-2.5 py-1.5 font-mono">
                      <button type="button" onClick={() => toggle(key)} aria-expanded={isOpen}
                              className="font-mono text-left hover:text-brand-400">{j.job_id}</button>
                    </td>
                    <td className="px-2.5 py-1.5">
                      <Link to={personLink(j.user_name)} className="hover:text-brand-400">{j.user_name}</Link>
                    </td>
                    </>)}
                    <td className={cn('px-2.5 py-1.5', (j.state || '').toUpperCase() === 'COMPLETED' ? 'text-muted-foreground' : 'text-red-400')}
                        title={j.state}>
                      {stateWord(j.state)}
                    </td>
                    <td className="px-2.5 py-1.5 text-right text-muted-foreground">{when(j.end_time)}</td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">{duration(j.runtime_seconds)}</td>
                    <td className="px-1.5 py-1.5">{as && <Chevron open={isOpen} />}</td>
                  </tr>
                  {isOpen && <Opened j={{ ...j, site: j.site || site }} as={as} site={site} cols={6} />}
                  </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {causes.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-sm font-semibold">What nomad sees</h4>
          {causes.map((c, i) => (
            <div key={i} className={cn('rounded-md border p-2.5 text-xs',
              (c.severity || c.confidence) === 'high' ? 'border-red-500/30 bg-red-500/10' : 'border-amber-500/30 bg-amber-500/10')}>
              <span className="font-medium">{c.issue || c.cause}</span>
              {c.detail && <span className="text-muted-foreground"> · {c.detail}</span>}
            </div>
          ))}
          {checks.length > 0 && (
            <ul className="space-y-1 pt-1">
              {checks.map((r, i) => (
                <li key={i} className="flex items-start gap-1.5 text-xs text-muted-foreground">
                  <ArrowRight className="h-3 w-3 mt-0.5 shrink-0 text-brand-400" />
                  <span className="break-words">{r}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {showDiagnosticsLink && (
        <Link to={`/diagnostics?tab=nodes&node=${encodeURIComponent(diag.node_name)}&cluster=${encodeURIComponent(diag.cluster)}`}
              className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
          Open in Diagnostics <ArrowRight className="h-3 w-3" />
        </Link>
      )}
    </div>
  )
}

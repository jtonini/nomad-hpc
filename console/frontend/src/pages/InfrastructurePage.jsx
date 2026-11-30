// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
import { useMachineNotes } from '@/components/common/MachineName'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import {
  Building2, Loader2, AlertTriangle, Server, MonitorPlay,
  Cpu, Clock, Users, HardDrive, Boxes, XCircle, ChevronDown, ChevronRight,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { BusyTimes } from '@/components/BusyTimes'
import { Databases } from '@/components/Databases'
import { currentUser, isStaff } from '@/lib/session'
import { MaintenanceTag, useMaintenance } from '@/components/Maintenance'
import { clusterJobsLink, jobsTitle, peopleNote, personLink, roleKind, sourceLink, sourceTitle } from '@/lib/dashLinks'

const KIND_META = {
  cluster: { icon: Server, label: 'HPC Cluster' },
  interactive: { icon: MonitorPlay, label: 'Interactive Server' },
  workstation_fleet: { icon: Cpu, label: 'Workstation Fleet' },
}

const FLAG_TEXT = {
  high_wait: 'Long queue — capacity constrained',
  stale_sessions: 'Idle sessions holding memory',
}

// to (fix 115): the figure opens the page with what it counts.
function Metric({ icon: Icon, label, value, highlight, help, to, title }) {
  const figure = <span className={cn('font-medium', highlight ? 'text-red-400' : 'text-foreground')}>{value}</span>
  return (
    <div className="flex items-center gap-2">
      <Icon className={cn('h-4 w-4', highlight ? 'text-red-400' : 'text-muted-foreground')} />
      <span className="text-muted-foreground">{label}:</span>
      {to ? (
        <Link to={to} title={title}
              className="rounded underline decoration-dotted underline-offset-4 hover:text-brand-400 hover:decoration-solid focus:outline-none focus-visible:ring-1 focus-visible:ring-brand-400">
          {figure}
        </Link>
      ) : figure}
      {help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
    </div>
  )
}

const FAILED_STATES = ['FAILED', 'OUT_OF_MEMORY', 'TIMEOUT', 'NODE_FAIL']

const fmtWait = (h) => (h == null ? '\u2014' : h >= 48 ? `${(h / 24).toFixed(0)} days` : `${h}h`)

function ExpandableMetric({ icon: Icon, label, value, highlight, expanded, onToggle, help }) {
  return (
    <div className="flex items-center gap-2">
      <button onClick={onToggle} aria-expanded={expanded}
        className="flex items-center gap-2 text-left hover:opacity-80">
        <Icon className={cn('h-4 w-4', highlight ? 'text-red-400' : 'text-muted-foreground')} />
        <span className="text-muted-foreground">{label}:</span>
        <span className={cn('font-medium', highlight ? 'text-red-400' : 'text-foreground')}>{value}</span>
        <ChevronDown className={cn('h-3.5 w-3.5 text-muted-foreground transition-transform',
          expanded && 'rotate-180')} />
      </button>
      {help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
    </div>
  )
}

function ClusterCard({ src, days, role = 'viewer' }) {
  const m = src.metrics
  const d = src.details || {}
  const longWait = src.flag === 'high_wait'
  const [open, setOpen] = useState(null)  // 'people' | 'wait' | 'failure' | null
  const toggle = (k) => setOpen(open === k ? null : k)
  const me = currentUser()?.username
  // Each figure opens what it counts (fix 115), as the role may see it.
  const jobsTo = clusterJobsLink({ cluster: src.name, days })
  const people = Array.isArray(d.people) ? d.people : null
  const nodesTo = sourceLink(src, role)

  return (
    <>
      <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
        <Metric icon={Boxes} label="Jobs" value={m.jobs.toLocaleString()} to={jobsTo}
          title={jobsTitle(role, `Jobs on ${src.name} that ended in the last ${days} days`)}
          help={`Jobs submitted on ${src.name} in the last ${days} days. The number opens those that have ended, newest first: ${role === 'staff' ? 'everyone\'s' : role === 'pi' ? 'yours and your labs\' members\'' : 'yours'}.`} />
        {people ? (
          <ExpandableMetric icon={Users} label="People" value={m.users}
            expanded={open === 'people'} onToggle={() => toggle('people')}
            help={`People who submitted jobs on ${src.name} in the last ${days} days. Click for ${role === 'staff' ? 'who they are' : role === 'pi' ? 'your labs\' members among them' : 'your own'}: their jobs and how many failed.`} />
        ) : (
          <Metric icon={Users} label="People" value={m.users} />
        )}
        <Metric icon={Server} label="Nodes" value={m.nodes} to={nodesTo} title={nodesTo ? `${src.name}'s nodes` : undefined} />
        <div />
        <ExpandableMetric icon={Clock} label="Median wait" value={fmtWait(m.median_wait_hours)}
          highlight={longWait} expanded={open === 'wait'} onToggle={() => toggle('wait')}
          help={`From when a job could start to when it did, for the ${(m.started_jobs ?? 0).toLocaleString()} jobs submitted in the last ${days} days that have started: half waited less than this. Time spent waiting for another job to finish, or for a start time the job was given, doesn't count; jobs recorded before nomad 1.13 count from submission. A job on hold counts as waiting. Click for each partition.`} />
        <ExpandableMetric icon={XCircle} label="Failure rate" value={m.failure_rate == null ? '\u2014' : `${m.failure_rate}%`}
          expanded={open === 'failure'} onToggle={() => toggle('failure')}
          help={`Of the ${(m.ended_jobs ?? 0).toLocaleString()} jobs that ended in the last ${days} days, the share that failed, ran out of memory, ran out of time or lost their node. Cancelled jobs count as ended, not failed. Click for the causes.`} />
      </div>

      {open === 'people' && people && (
        <div className="mt-3 rounded-md border border-border bg-muted/20 p-3 text-xs">
          <div className="text-muted-foreground mb-2">
            {role === 'staff' ? 'Who' : role === 'pi' ? 'Your labs\' members among those who' : 'You, among those who'} submitted on {src.name} in the last {days} days, most jobs first:
          </div>
          {people.length === 0 ? (
            <p className="text-muted-foreground">{role === 'viewer' ? 'You submitted none here in this time.' : 'None of them.'}</p>
          ) : (
            <table className="w-full">
              <thead className="text-muted-foreground">
                <tr>
                  <th className="text-left font-medium pb-1">Person</th>
                  <th className="text-right font-medium pb-1">Jobs</th>
                  <th className="text-right font-medium pb-1">Failed</th>
                </tr>
              </thead>
              <tbody>
                {people.map((p) => {
                  const to = personLink(p.user, { role, me })
                  const failedTo = p.failed ? clusterJobsLink({ cluster: src.name, days, states: FAILED_STATES }) : null
                  return (
                    <tr key={p.user}>
                      <td className="py-0.5 font-mono">
                        {to ? <Link to={to} className="text-brand-400 hover:underline">{p.user}</Link> : p.user}
                      </td>
                      <td className="py-0.5 text-right tabular-nums">{p.jobs.toLocaleString()}</td>
                      <td className={cn('py-0.5 text-right tabular-nums', p.failed ? 'text-red-400' : 'text-muted-foreground')}>
                        {failedTo && (p.user === me || role !== 'viewer')
                          ? <Link to={`${failedTo}&user_name=${encodeURIComponent(p.user)}`} className="hover:underline">{p.failed}</Link>
                          : p.failed}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
          {peopleNote(people.length, d.people_others, role) && (
            <div className="text-muted-foreground mt-2">{peopleNote(people.length, d.people_others, role)}.</div>
          )}
        </div>
      )}

      {open === 'wait' && d.wait && (
        <div className="mt-3 rounded-md border border-border bg-muted/20 p-3 text-xs">
          <div className="text-muted-foreground mb-2">Wait by partition, jobs submitted in the last {days} days that have started (p90: nine in ten started within this):</div>
          <table className="w-full">
            <thead className="text-muted-foreground">
              <tr>
                <th className="text-left font-medium pb-1">Partition</th>
                <th className="text-right font-medium pb-1">Jobs</th>
                <th className="text-right font-medium pb-1">Median</th>
                <th className="text-right font-medium pb-1">p90</th>
                <th className="text-right font-medium pb-1">Max</th>
              </tr>
            </thead>
            <tbody>
              {d.wait.map((w, i) => {
                const bad = w.median_hours >= 24
                return (
                  <tr key={i} className={cn(bad && 'text-red-400')}>
                    <td className="py-0.5 font-mono">{w.partition}</td>
                    <td className="py-0.5 text-right">{w.jobs}</td>
                    <td className="py-0.5 text-right font-medium">{fmtWait(w.median_hours)}</td>
                    <td className="py-0.5 text-right">{fmtWait(w.p90_hours)}</td>
                    <td className="py-0.5 text-right">{fmtWait(w.max_hours)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {role === 'staff' && (
            <Link to="/predict" className="mt-2 inline-block text-brand-400 hover:underline">Queue waits: by partition and size, over time</Link>
          )}
        </div>
      )}

      {open === 'failure' && d.failure && (
        <div className="mt-3 rounded-md border border-border bg-muted/20 p-3 text-xs">
          <div className="text-muted-foreground mb-2">Failures by cause, jobs that ended in the last {days} days:</div>
          <div className="flex flex-wrap gap-2">
            {d.failure.map((f, i) => (
              <Link key={i} to={clusterJobsLink({ cluster: src.name, days, states: [f.state] })}
                    title={jobsTitle(role, `Jobs on ${src.name} that ended ${f.state.replace(/_/g, ' ').toLowerCase()}`)}
                    className="px-2 py-1 rounded bg-card border border-border hover:border-brand-400/60">
                <span className="font-mono">{f.state.replace(/_/g, ' ').toLowerCase()}</span>
                <span className="text-muted-foreground"> · {f.count}</span>
              </Link>
            ))}
          </div>
          <div className="text-muted-foreground mt-2">
            Out of memory: the job used more memory than it asked for. Timeout: it ran past the
            time it asked for. Node fail: the node went down under it, not the job's doing. Each
            opens those jobs{role === 'staff' ? '' : role === 'pi' ? " (yours and your labs' members')" : ' (yours)'}.
          </div>
        </div>
      )}
    </>
  )
}

function InteractiveCard({ src, role = 'viewer' }) {
  const m = src.metrics
  // Who: on Interactive servers, for staff (fix 115); a count for anyone else.
  const whoTo = role === 'staff' ? sourceLink(src, role) : null
  return (
    <>
      <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
        <Metric icon={Boxes} label="Sessions" value={m.sessions}
          help="RStudio and Jupyter sessions open at the last reading, and the memory they hold together. A notebook's kernel is a session of its own." />
        <Metric icon={Users} label="People" value={m.users} to={whoTo} title={whoTo ? `Who is on ${src.name} now` : undefined} />
        <Metric icon={HardDrive} label="Memory" value={`${m.memory_gb} GB`} />
        <Metric icon={Clock} label="Idle / stale" value={`${m.idle} / ${m.stale}`} highlight={src.flag === 'stale_sessions'}
          help="Idle: sessions that have used under 1% of a core on average since they opened. Stale: idle ones open a day or more (the collector's setting, 24 hours unless changed). Both still hold their memory." />
      </div>
      {src.stale && (
        <div className="mt-2 text-xs text-amber-400">
          last reading {src.age_hours == null ? 'unknown' : src.age_hours >= 48 ? `${Math.round(src.age_hours / 24)} days ago` : `${Math.round(src.age_hours)} h ago`}
        </div>
      )}
    </>
  )
}

function WorkstationCard({ src, days, role = 'viewer' }) {
  const m = src.metrics
  // Each machine and who is on it: Diagnostics for staff, My Lab for a PI (fix 115).
  const to = sourceLink(src, role)
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
      <Metric icon={Cpu} label="Workstations" value={m.hosts} to={to} title={to ? sourceTitle(src, to) : undefined} />
      <Metric icon={Users} label="People" value={m.active_users} to={to} title={to ? sourceTitle(src, to) : undefined}
        help={`People with a session on any of them in the last ${days} days. System accounts are left out.`} />
    </div>
  )
}

const CARD_BODY = {
  cluster: ClusterCard,
  interactive: InteractiveCard,
  workstation_fleet: WorkstationCard,
}

// Each card opens its system's detail (fix 53), where the role may look:
// a cluster's nodes for everyone, an interactive server's sessions for staff,
// the workstations on Diagnostics (staff) or My Lab (a PI).
function SourceCard({ src, days, role }) {
  const meta = KIND_META[src.kind] || { icon: Server, label: src.kind }
  const Icon = meta.icon
  const Body = CARD_BODY[src.kind] || (() => null)
  const flagged = !!src.flag
  const to = sourceLink(src, role)
  const noteOf = useMachineNotes()
  const { bySite: inMaintenance } = useMaintenance()
  return (
    <div className={cn(
      'rounded-lg border p-5',
      flagged ? 'border-red-500/30 bg-red-500/5' : 'border-border bg-card'
    )}>
      <div className="flex items-center justify-between gap-2 mb-1">
        <div className="flex items-center gap-2.5 min-w-0">
          <Icon className={cn('h-5 w-5 shrink-0', flagged ? 'text-red-400' : 'text-brand-500')} />
          {to ? (
            <Link to={to} title={sourceTitle(src, to)}
                  className="group inline-flex items-center gap-1 min-w-0 hover:text-brand-400">
              <h3 className="text-base font-semibold font-mono truncate">{src.name}</h3>
              <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground group-hover:text-brand-400" />
            </Link>
          ) : (
            <h3 className="text-base font-semibold font-mono truncate">{src.name}</h3>
          )}
        </div>
        <span className="text-[10px] uppercase tracking-wide text-muted-foreground shrink-0">{meta.label}</span>
      </div>
      {noteOf(src.name) && <p className="mb-2 text-xs text-muted-foreground">{noteOf(src.name)}</p>}
      {/* In declared maintenance (fix 93): said so on a site's card (a cluster, an interactive server).
          The workstations' card is a fleet from several sites: the line at the top of the page says it. */}
      <MaintenanceTag window={inMaintenance[src.name]} className="mb-2" />
      {flagged && (
        <div className="flex items-center gap-1.5 text-xs text-red-400 mb-3">
          <AlertTriangle className="h-3.5 w-3.5" /> {FLAG_TEXT[src.flag] || 'Needs attention'}
        </div>
      )}
      <div className="mt-3">
        <Body src={src} role={role} days={src.kind === 'workstation_fleet' ? days.workstation : days.cluster} />
      </div>
    </div>
  )
}

export function InfrastructurePage() {
  const { data, loading, error } = useApi('/infrastructure/', { refreshInterval: 30000 })
  const staff = isStaff()
  const scope = useApi(staff ? null : '/diagnostics/scope', { enabled: !staff })
  const role = roleKind({ staff, labs: scope.data?.labs })

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading infrastructure...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const { sources } = data
  const days = { cluster: data.cluster_days ?? 30, workstation: data.workstation_days ?? 7 }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Building2 className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Systems and busy times</h1>
        <span className="text-sm text-muted-foreground">{sources.length} monitored sources</span>
      </div>
      <p className="text-sm text-muted-foreground -mt-2">
        How each part of the research-computing environment is being used: clusters over the
        last {days.cluster} days (jobs submitted, the people who submitted them, nodes in the
        latest report), interactive servers now, workstations over the last {days.workstation} days.
        Flagged: a cluster whose median wait is a day or more, or a server with sessions left idle.
        A name with an arrow opens that system's detail.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {sources.map((s, i) => <SourceCard key={i} src={s} days={days} role={role} />)}
      </div>
      <BusyTimes role={role} />
      {/* nomad's own databases at every site (fix 143): staff only */}
      {staff && <Databases />}
    </div>
  )
}

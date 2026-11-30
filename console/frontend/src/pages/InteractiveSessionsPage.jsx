// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
import { useApi } from '@/hooks/useApi'
import {
  MonitorPlay, Loader2, AlertTriangle, Clock, MemoryStick,
  Users, Boxes, Moon, Cpu,
} from 'lucide-react'
import { useState } from 'react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { isAdmin, viewingAs } from '@/lib/session'
import { idleWords, issueSessions, liveIndex } from '@/lib/interactiveActions'
import {
  IssueDetails, IssueToggle, SessionTable, ServerPanel, useInteractiveReady, useLook,
} from '@/components/interactive/InteractiveActions'

const gb = (mb) => (mb / 1024).toFixed(1)

// A session's age: hours under two days, then days.
const age = (h) => (h == null ? '\u2014' : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`)

// One row per person: how many sessions, how many idle, their memory and the
// oldest one's age. Opening a row lists that person's sessions. A list of
// every session repeats one person's name dozens of times.
function byPerson(sessions) {
  const people = {}
  for (const s of sessions) {
    const p = (people[s.user] ||= { user: s.user, sessions: [], idle: 0, mem_mb: 0, oldest: 0, types: {}, longest: null })
    p.sessions.push(s)
    p.mem_mb += s.mem_mb || 0
    if (s.is_idle) p.idle += 1
    p.oldest = Math.max(p.oldest, s.age_hours || 0)
    // The session idle longest (nomad 1.43: when each last used CPU).
    if (s.idle_hours != null && (!p.longest || s.idle_hours > p.longest.idle_hours)) p.longest = s
    p.types[s.session_type] = (p.types[s.session_type] || 0) + 1
  }
  return Object.values(people).sort((a, b) => b.sessions.length - a.sessions.length || b.oldest - a.oldest)
}

function PersonRows({ sessions, showIdleOnly = false, act }) {
  const [open, setOpen] = useState(null)
  const people = byPerson(sessions)
  return (
    <div className="divide-y divide-border/60">
      {people.map((p) => (
        <div key={p.user}>
          <button type="button" onClick={() => setOpen(open === p.user ? null : p.user)}
                  aria-expanded={open === p.user}
                  className="w-full flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-1.5 text-left text-xs hover:bg-muted/30 rounded px-1">
            <span>
              <span className="text-foreground font-medium">{p.user}</span>
              <span className="text-muted-foreground">
                {' · '}{p.sessions.length} {p.sessions.length === 1 ? 'session' : 'sessions'}
                {!showIdleOnly && p.idle > 0 && <>, {p.idle} idle</>}
                {' · '}{Object.entries(p.types).map(([t, n]) => (n > 1 ? `${t} ×${n}` : t)).join(', ')}
              </span>
            </span>
            <span className="text-muted-foreground tabular-nums">
              {gb(p.mem_mb)} GB
              {p.longest && <> · longest {idleWords(p.longest.idle_hours, p.longest.idle_at_least)}</>}
              {' · '}oldest open {age(p.oldest)}
            </span>
          </button>
          {open === p.user && (
            <div className="pl-6 mb-2">
              <ServerOfKernels person={p} act={act} />
              <SessionTable sessions={p.sessions} {...act} />
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// A person whose Jupyter kernels are listed here: their Jupyter server, which
// stops them all at once, when it isn't listed itself.
function ServerOfKernels({ person, act }) {
  const kernels = person.sessions.filter((s) => s.session_type.startsWith('Jupyter (')).length
  const listed = person.sessions.some((s) => s.session_type === 'Jupyter Server')
  const server = (act?.all || []).filter((s) => s.user === person.user && s.session_type === 'Jupyter Server')
  if (!act?.canAct || kernels < 2 || listed || !server.length) return null
  return (
    <div className="mb-1 rounded-md border border-border/60 px-2 py-1">
      <div className="text-[11px] text-muted-foreground">
        Their Jupyter server: stopping it stops all {kernels} of these kernels at once.
      </div>
      <SessionTable sessions={server} {...act} />
    </div>
  )
}

function StatCard({ icon: Icon, label, value, sub, help }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <div className="flex items-center justify-between mb-1">
        <span className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground uppercase tracking-wide">
          {label}{help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
        </span>
        <Icon className="h-4 w-4 text-muted-foreground" />
      </div>
      <div className="text-2xl font-semibold">{value}</div>
      {sub && <div className="text-xs text-muted-foreground mt-0.5">{sub}</div>}
    </div>
  )
}

export function InteractiveSessionsPage() {
  const { data, loading, error } = useApi('/interactive/', { refreshInterval: 15000 })
  const site = data?.summary?.source_site || null
  const admin = isAdmin() && !viewingAs()
  const ready = useInteractiveReady(admin ? site : null)
  const { look, looking, error: lookError, ask } = useLook(site, ready)
  const [issue, setIssue] = useState(null)        // the issue opened: stale, memory, idle

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading interactive sessions...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const { summary, by_type, users, sessions, alerts, thresholds } = data
  // The machine now (mpstat) and the sessions' lifetime averages (ps), fix 53.
  const cpus = data.cpus
  const lifetime = data.sessions_lifetime_cpus ?? null
  const hasAlerts = alerts.stale_sessions.length || alerts.memory_hogs.length || alerts.idle_session_hogs.length
  // Acting on sessions (fix 104): administrators, with nomad 1.43 on the hub and the server.
  const canAct = Boolean(admin && ready?.ok)
  const index = look ? liveIndex(look) : null
  // After a change, the look is looked at again (when there is one): what the server has now.
  const onChanged = () => { if (look) ask() }
  const act = { site, ready, index, canAct, staleHours: look?.stale_hours, onChanged, all: sessions }
  const details = (which) => issue === which && <IssueDetails issue={which} data={data} {...act} />
  const toggle = (which) => () => setIssue(issue === which ? null : which)

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <MonitorPlay className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Interactive Sessions</h1>
        {/* "local" is only the collector's default name for its own machine. */}
        {(summary.source_site || (summary.server_id && summary.server_id !== 'local')) && (
          <span className="text-xs text-muted-foreground font-mono">{summary.source_site || summary.server_id}</span>
        )}
      </div>

      {/* Summary */}
      <div className={cn('grid grid-cols-2 gap-3', cpus ? 'md:grid-cols-3 lg:grid-cols-5' : 'md:grid-cols-4')}>
        {cpus && (
          <StatCard icon={Cpu} label="CPUs in use now"
                    value={<>{Math.round(cpus.in_use).toLocaleString()} <span className="text-base font-normal text-muted-foreground">of {cpus.total.toLocaleString()}</span></>}
                    sub={cpus.stale
                      ? <span className="text-amber-400">last reading {age(cpus.age_hours)} ago</span>
                      : `${cpus.busy_percent}% busy${cpus.saturated ? ` · ${cpus.saturated} at full use` : ''}`}
                    help={<>The whole machine, sessions or not, from its latest mpstat reading: the share of
                      its CPUs busy, times how many it has. mpstat counts logical CPUs (two per core with
                      hyperthreading), so these are CPUs, not cores.
                      {lifetime != null && <> The sessions listed have used {lifetime} CPUs on average
                      since each one opened: ps's %CPU is a process's average over its whole life, so it
                      is not what they use now. What each session uses now isn't collected.</>}</>} />
        )}
        <StatCard icon={Boxes} label="Sessions" value={summary.total_sessions} sub={`${summary.idle_sessions} idle`} />
        <StatCard icon={MemoryStick} label="Memory" value={`${summary.total_memory_gb} GB`} sub="across all sessions" />
        <StatCard icon={Users} label="Users" value={summary.unique_users} />
        <StatCard icon={Moon} label="Idle" value={summary.idle_sessions} sub={`of ${summary.total_sessions}`} />
      </div>
      {lifetime != null && summary.total_sessions > 0 && (
        <p className="text-xs text-muted-foreground -mt-3">
          {cpus ? `Now: ${Math.round(cpus.in_use)} of ${cpus.total} CPUs busy on the machine (mpstat). ` : ''}
          The sessions' own CPU is ps's lifetime average: together they have used {lifetime} CPUs on average
          since each opened; what each uses at this moment isn't collected.
        </p>
      )}

      {canAct && (
        <ServerPanel site={site} ready={ready} look={look} looking={looking} lookError={lookError} onLook={ask}
          onChanged={onChanged} />
      )}
      {admin && site && ready && !ready.ok && ready.why && (
        <p className="text-xs text-muted-foreground">Acting on {site}'s sessions from here: {ready.why}</p>
      )}

      {/* Alerts */}
      {hasAlerts ? (
        <div className="space-y-3">
          <h2 className="text-sm font-medium text-muted-foreground uppercase tracking-wide">Needs attention</h2>

          {alerts.stale_sessions.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4">
              <IssueToggle open={issue === 'stale'} onToggle={toggle('stale')} className="mb-2 text-amber-400"
                more={canAct ? 'What this means, and clear them all' : 'What this means'} after={<>
                <span className="font-normal text-muted-foreground">
                  {alerts.stale_sessions.length} sessions, {new Set(alerts.stale_sessions.map((s) => s.user)).size} people
                </span>
                <InfoTip label="What makes a session stale">
                  A session open at least {thresholds.idle_session_hours} hours and idle at least that
                  long: it hasn't used CPU since (nomad 1.43 watches when each session last did).
                  Where that isn't known yet, it reads as idle by ps's %CPU, its average over its
                  whole life, which can mislead: one that worked hard and then sat for days still
                  reads as active. Open a person to see each of their sessions, how long each has
                  been idle, and, for an administrator, Suspend or Stop. Where an idle culler is set
                  up (JupyterHub's, or RStudio's session timeout), it closes sessions like these.
                </InfoTip>
              </>}>
                <Clock className="h-4 w-4" /> Stale sessions: idle, open {thresholds.idle_session_hours} h or more
              </IssueToggle>
              <PersonRows sessions={alerts.stale_sessions} showIdleOnly act={act} />
              {details('stale')}
            </div>
          )}

          {alerts.memory_hogs.length > 0 && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-4">
              <IssueToggle open={issue === 'memory'} onToggle={toggle('memory')} className="mb-2 text-red-400">
                <MemoryStick className="h-4 w-4" /> Memory hogs (≥ {gb(thresholds.memory_hog_mb)} GB)
              </IssueToggle>
              <SessionTable sessions={alerts.memory_hogs} {...act} />
              {details('memory')}
            </div>
          )}

          {alerts.idle_session_hogs.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4">
              <IssueToggle open={issue === 'idle'} onToggle={toggle('idle')} className="mb-2 text-amber-400">
                <Moon className="h-4 w-4" /> Users holding many idle sessions (&gt; {thresholds.max_idle_sessions})
              </IssueToggle>
              <PersonRows sessions={issueSessions('idle', data)} showIdleOnly act={act} />
              {details('idle')}
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground text-center">
          No stale or oversized sessions — the interactive server looks healthy.
        </div>
      )}

      {/* By type */}
      <div>
        <h2 className="text-sm font-medium text-muted-foreground uppercase tracking-wide mb-2">By session type</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {Object.entries(by_type).map(([type, t]) => (
            <div key={type} className="rounded-lg border border-border bg-card p-3">
              <div className="text-sm font-medium">{type}</div>
              <div className="text-xs text-muted-foreground mt-1">
                {t.total} sessions · {t.idle} idle · {gb(t.memory_mb)} GB
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Sessions by person */}
      <div>
        <h2 className="text-sm font-medium text-muted-foreground uppercase tracking-wide mb-2">
          All sessions, by person
        </h2>
        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <PersonRows sessions={sessions} act={act} />
        </div>
      </div>
    </div>
  )
}

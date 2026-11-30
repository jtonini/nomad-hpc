// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Research groups over a window (fix 66): one row each, sorted as
// asked; a row opens under itself to where the group runs, its report (the
// scores Group reports used to show on a page of their own) and its members.
// The figures are nomad's (the same as Labs and Needs attention). Staff only.
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { AlertTriangle, ChevronDown, Loader2, UsersRound } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { MachineName } from '@/components/common/MachineName'
import { Score, plural } from '@/components/Scores'
import { GroupReport } from '@/pages/EduReportsPage'
import { sortRows } from '@/lib/sort'

const WINDOWS = [7, 30, 90]
const FLAG_META = {
  high_wait: { text: 'Long queues', color: 'text-amber-400' },
  high_failures: { text: 'High failure rate', color: 'text-red-400' },
  gpu_underused: { text: 'GPUs underused', color: 'text-sky-400' },
}
// What a group list can be sorted by, and which way first.
// Name first (João, 27 Oct): groups are looked up by name.
const SORTS = [
  { key: 'name', label: 'Name (A–Z)', dir: 'asc' },
  { key: 'jobs', label: 'Most jobs', dir: 'desc' },
  { key: 'failed_pct', label: 'Highest failure share', dir: 'desc' },
  { key: 'wait_median_min', label: 'Longest wait', dir: 'desc' },
  { key: 'score', label: 'Lowest score', dir: 'asc' },
  { key: 'active_members', label: 'Most active members', dir: 'desc' },
]

const IDLE = '\u0000idle'
// A failure share or a wait over too few jobs sorts after the rest (as the
// flags need MIN_JOBS behind them), in either direction.
const accessors = (min) => ({
  failed_pct: (g) => (g.judged >= min ? g.failed_pct : null),
  wait_median_min: (g) => (g.wait_jobs >= min ? g.wait_median_min : null),
})

const num = (v, digits = 0) =>
  v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits })
export function fmtWait(min) {
  if (min == null) return '—'
  if (min < 60) return `${Math.round(min)} min`
  if (min < 48 * 60) return `${Math.round(min / 60)} h`
  return `${Math.round(min / 1440)} days`
}

function Flags({ flags }) {
  if (!flags?.length) return null
  return (
    <span className="inline-flex flex-wrap gap-x-3 gap-y-0.5">
      {flags.map((f) => {
        const m = FLAG_META[f] || { text: f, color: 'text-muted-foreground' }
        return (
          <span key={f} className={cn('inline-flex items-center gap-1 text-xs', m.color)}>
            <AlertTriangle className="h-3 w-3" /> {m.text}
          </span>
        )
      })}
    </span>
  )
}

function Figure({ label, value, warn, help }) {
  return (
    <span className="inline-flex items-baseline gap-1 text-xs">
      <span className="text-muted-foreground">{label}</span>
      <span className={cn('tabular-nums font-medium', warn ? 'text-red-400' : 'text-foreground')}>{value}</span>
      {help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
    </span>
  )
}

// Where a group's jobs ran, worked out when its row opens.
function BySite({ group, days }) {
  const { data, loading, error } = useApi(`/groups/sites?group=${encodeURIComponent(group)}&days=${days}`)
  if (loading && !data) return <div className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Where it runs...</div>
  if (error || data?.detail) return <p className="text-xs text-destructive">{data?.detail || error}</p>
  const sites = data?.sites || []
  if (!sites.length) return null
  return (
        <div className="rounded-md border border-border bg-muted/20 p-3 text-xs">
          <div className="mb-2 text-muted-foreground">Where it runs, in the last {days} days</div>
          <table className="w-full">
            <thead className="text-muted-foreground">
              <tr>
                <th className="pb-1 text-left font-medium">Site</th>
                <th className="pb-1 text-right font-medium">Jobs</th>
                <th className="pb-1 text-right font-medium">Failed</th>
                <th className="pb-1 text-right font-medium">Median wait</th>
                <th className="pb-1 text-right font-medium">CPU used</th>
              </tr>
            </thead>
            <tbody>
              {sites.map((s) => (
                <tr key={s.site == null ? '\u0000' : `site:${s.site}`}>
                  <td className="py-0.5 font-mono">{s.site ? <MachineName name={s.site} /> : 'this site'}</td>
                  <td className="py-0.5 text-right tabular-nums">{num(s.jobs)}</td>
                  <td className="py-0.5 text-right tabular-nums">{s.failed_pct == null ? '—' : `${num(s.failed_pct, 1)}%`}</td>
                  <td className="py-0.5 text-right tabular-nums">{fmtWait(s.wait_median_min)}</td>
                  <td className="py-0.5 text-right tabular-nums">{s.cpu_used_pct == null ? '—' : `${num(s.cpu_used_pct)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
  )
}

function Detail({ g, days }) {
  return (
    <div className="space-y-4 border-t border-border px-4 py-4">
      <BySite group={g.name} days={days} />
      <GroupReport group={g.name} days={days} />
      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground">
          {plural(g.members, 'member')}{g.listed_without_account ? `; ${g.listed_without_account} listed without an account` : ''}
        </summary>
        <p className="mt-2 font-mono leading-relaxed">{g.member_list.join(', ')}</p>
      </details>
    </div>
  )
}

function GroupRow({ g, score, days, open, onToggle, focus }) {
  const ref = useRef(null)
  const button = useRef(null)
  useEffect(() => {
    if (open && ref.current) ref.current.scrollIntoView({ block: 'nearest' })
  }, [open])
  // Opened from the idle groups below: the keyboard goes with it.
  useEffect(() => { if (focus) button.current?.focus() }, [focus])
  const gpu = g.gpu_busy_pct != null ? `${plural(g.gpu_jobs, 'job')}, ${num(g.gpu_busy_pct)}% busy` : null
  return (
    <div ref={ref} className={cn('rounded-lg border scroll-mt-2',
      g.flags.length ? 'border-amber-500/30 bg-amber-500/5' : 'border-border bg-card')}>
      <button ref={button} type="button" onClick={onToggle} aria-expanded={open}
              className="w-full px-4 py-3 text-left hover:bg-muted/20">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <span className="inline-flex items-center gap-2">
            <ChevronDown className={cn('h-4 w-4 text-muted-foreground transition-transform', open && 'rotate-180')} />
            <span className="font-mono font-semibold">{g.name}</span>
            <Flags flags={g.flags} />
          </span>
          <span className="text-xs text-muted-foreground">
            {g.active_members} of {plural(g.members, 'member')} ran jobs
          </span>
        </div>
        <div className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1 pl-6">
          <Figure label="Jobs" value={num(g.jobs)} />
          <Figure label="Failed" value={g.failed_pct == null ? '—' : `${num(g.failed_pct, 1)}%`}
                  warn={g.flags.includes('high_failures')} />
          <Figure label="Median wait" value={fmtWait(g.wait_median_min)} warn={g.flags.includes('high_wait')} />
          <Figure label="CPU used" value={g.cpu_used_pct == null ? '—' : `${num(g.cpu_used_pct)}%`} />
          {gpu && <Figure label="GPU" value={gpu} warn={g.flags.includes('gpu_underused')} />}
          {score != null && <span className="text-xs text-muted-foreground">median score <Score value={score} /></span>}
        </div>
      </button>
      {open && <Detail g={g} days={days} />}
    </div>
  )
}

// A group the address opens that isn't among the rows (not a research group
// here, or no one in it now): said so, with its report.
function NotListed({ name, days, onClose }) {
  return (
    <div className="rounded-lg border border-border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <span className="inline-flex items-center gap-2">
          <span className="font-mono font-semibold">{name}</span>
          <span className="text-xs text-muted-foreground">
            not among the groups here: not a research group, or no members now
          </span>
        </span>
        <button type="button" onClick={onClose} className="text-xs text-muted-foreground hover:text-foreground">Close</button>
      </div>
      <div className="border-t border-border px-4 py-4"><GroupReport group={name} days={days} /></div>
    </div>
  )
}

export function GroupsPage() {
  const [params, setParams] = useSearchParams()
  const days = WINDOWS.includes(Number(params.get('days'))) ? Number(params.get('days')) : 30
  const sortKey = SORTS.some((s) => s.key === params.get('sort')) ? params.get('sort') : 'name'
  // The open rows are in the address (?group=, once each), so a link or a
  // reload opens the same ones.
  const opened = params.getAll('group').filter((g) => g.trim())
  const open = new Set(opened)
  const { data, loading, error } = useApi(`/groups/?days=${days}`)
  // Each group's median member score, over the same members and days.
  const { data: scored } = useApi(`/groups/scores?days=${days}`)
  const [focus, setFocus] = useState(null)
  const idleSummary = useRef(null)
  // A row closed that goes back among the idle groups: the keyboard goes to their list.
  useEffect(() => { if (focus === IDLE) idleSummary.current?.focus() }, [focus])

  const set = (k, v) => {
    const next = new URLSearchParams(params)
    if (v == null) next.delete(k); else next.set(k, v)
    setParams(next, { replace: true })
  }
  // moveTo: the row's name (opened from the idle list), IDLE (an idle row
  // closed), or nothing.
  const toggle = (name, moveTo = null) => {
    const next = new URLSearchParams(params)
    const now = next.getAll('group').filter((g) => g.trim())
    next.delete('group')
    for (const g of now.includes(name) ? now.filter((x) => x !== name) : [...now, name]) next.append('group', g)
    setParams(next, { replace: true })
    setFocus(moveTo)
  }

  if (loading && !data) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading groups...</div>
  }
  if (error || data?.detail) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {data?.detail || error}</div>
  }

  const scores = scored?.scores || {}
  const groups = (data?.groups || []).map((g) => ({ ...g, score: scores[g.name]?.median ?? null }))
  const how = SORTS.find((s) => s.key === sortKey)
  const shown = sortRows(groups.filter((g) => g.jobs > 0 || open.has(g.name)), how.key, how.dir,
                         accessors(data?.limits?.min_jobs ?? 10))
  const ran = groups.filter((g) => g.jobs > 0).length
  const idle = groups.filter((g) => !(g.jobs > 0) && !open.has(g.name))
  const listed = new Set(groups.map((g) => g.name))
  const elsewhere = [...new Set(opened)].filter((n) => !listed.has(n))
  const limits = data?.limits || {}

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <UsersRound className="h-6 w-6 text-brand-500" />
          <h1 className="text-2xl font-semibold tracking-tight">Groups</h1>
          <span className="text-sm text-muted-foreground">
            {ran} of {plural(groups.length, 'group')} ran jobs in the last {days} days
          </span>
          <InfoTip label="Where these figures come from">
            Each group's members now (listed in the groups data, with an account) and their jobs that ended in the
            last {days} days, as nomad counts them on Labs too: Failed is the share that failed, timed out or ran
            out of memory, of the jobs that ran to an end (cancelled jobs and node failures apart); Median wait is
            from when a job could start; GPU is how busy the job's nodes' GPUs were while it ran, over GPU-hours (a
            job given some of a node's GPUs reads the node's average). Long queues: a median wait of{' '}
            {fmtWait(limits.long_wait_min)} or more; High failure rate: {limits.high_failed_pct}% or more and at
            least {limits.min_failed} failures; GPUs underused: under {limits.low_gpu_pct}% busy. Each needs at
            least {limits.min_jobs} jobs of its kind behind it. The median score is the median member's, the same
            members' as the report under the row. {data?.note}
          </InfoTip>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs text-muted-foreground" htmlFor="groups-sort">Sort</label>
          <select id="groups-sort" value={sortKey} onChange={(e) => set('sort', e.target.value === 'name' ? null : e.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1 text-xs">
            {SORTS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
          </select>
          <div className="inline-flex rounded-md border border-border p-0.5 text-xs">
            {WINDOWS.map((w) => (
              <button key={w} type="button" onClick={() => set('days', w === 30 ? null : String(w))}
                      className={cn('rounded px-2.5 py-1', w === days ? 'bg-brand-500/20 text-foreground' : 'text-muted-foreground hover:text-foreground')}>
                {w} days
              </button>
            ))}
          </div>
        </div>
      </div>

      {elsewhere.map((n) => <NotListed key={n} name={n} days={days} onClose={() => toggle(n)} />)}

      {groups.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-8 text-center text-sm text-muted-foreground">
          No research groups with members now
          {data?.pattern ? <> matching <span className="font-mono">{data.pattern}</span></> : ''} in the groups data.
        </div>
      ) : (
        <div className="space-y-2">
          {shown.map((g) => (
            <GroupRow key={g.name} g={g} score={g.score} days={days} open={open.has(g.name)}
                      focus={focus === g.name}
                      onToggle={() => toggle(g.name, open.has(g.name) && !(g.jobs > 0) ? IDLE : null)} />
          ))}
        </div>
      )}

      {idle.length > 0 && (
        <details className="rounded-lg border border-border bg-card px-4 py-3">
          <summary ref={idleSummary} className="cursor-pointer text-sm text-muted-foreground">
            {plural(idle.length, 'group')} with no jobs in the last {days} days
          </summary>
          <div className="mt-3 flex flex-wrap gap-2">
            {idle.map((g) => (
              <button key={g.name} type="button" onClick={() => toggle(g.name, g.name)}
                      className="rounded border border-border px-2 py-0.5 font-mono text-xs text-muted-foreground hover:text-foreground">
                {g.name} <span className="opacity-60">({g.members})</span>
              </button>
            ))}
          </div>
        </details>
      )}
    </div>
  )
}

import { useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { Loader2, AlertTriangle, Lock } from 'lucide-react'
import {
  Score, ScoreBar, Change, DIM_NAMES, DIM_ORDER, day, plural,
} from '@/components/Scores'
import { InfoTip } from '@/components/common/InfoTip'
import { SortTh } from '@/components/common/SortTh'
import { nextSort, sortRows } from '@/lib/sort'
import { weightWords, weightsOrNull } from '@/lib/flaggedJobs'

// Research groups, and one group's members, scored from their measured jobs.
// Every figure says how many people and jobs it rests on: a median over two
// people is shown as such, and members with no jobs are listed, not averaged
// in as zero.

function Loading() {
  return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading...</div>
}

function Failed({ message }) {
  return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {message}</div>
}

// "3 of 5 improved, 2 steady" -- over members with two measured weeks to compare.
function trendLine(t) {
  if (!t) return null
  const compared = (t.improving || 0) + (t.steady || 0) + (t.declining || 0)
  if (!compared) return null
  const parts = [`${t.improving} of ${compared} improved`]
  if (t.steady) parts.push(`${t.steady} steady`)
  if (t.declining) parts.push(`${t.declining} declined`)
  return `Over the period: ${parts.join(', ')}`
}

// One group's report (fix 66: shown under its row on Groups): the median
// member, the dimensions, what is most common to work on, and each member,
// sortable by any column.
const PEOPLE_SORT = { weakest: (p) => (p.weakest ? DIM_NAMES[p.weakest] : null) }

export function GroupReport({ group, days = 90 }) {
  const { data, loading, error } = useApi(`/edu/reports?group_name=${encodeURIComponent(group)}&days=${days}`)
  // Lowest overall first to begin with (nomad's order; ties by NetID, which
  // the sort keeps), marked on its header.
  const [sort, setSort] = useState({ key: 'overall', dir: 'asc' })
  if (loading) return <Loading />
  if (error || data?.error || data?.detail) return <Failed message={data?.error || data?.detail || error} />
  if (!Array.isArray(data?.people)) return <Failed message={`No report for ${group}`} />

  const gr = data
  const people = sortRows(gr.people || [], sort.key, sort.dir, PEOPLE_SORT)
  const o = gr.overall
  const sorting = { sort, onSort: (col, first) => setSort(nextSort(sort, col, first)), className: 'px-4 py-2.5' }
  // A change needs a first and a last week with measured jobs: not in a week.
  const changes = (gr.days || days) >= 14

  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">
        Scores: {plural(gr.members, 'member')} now · {gr.members_with_jobs} with jobs to score · {gr.members_scored} scored
        · {(gr.scored_jobs || 0).toLocaleString()} of the {(gr.jobs || 0).toLocaleString()} jobs that completed,
        failed, timed out or ran out of memory were measured
        {gr.sites?.length > 0 && ` · ${gr.sites.join(', ')}`}
        {' · '}{day(gr.since)} → {day(gr.until)}
      </p>
      {!o ? (
        <div className="rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">
          No member has a measured job in the last {gr.days} days, so there is nothing to score yet.
        </div>
      ) : (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="rounded-lg border border-border bg-card p-4">
            <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
              Median overall
              <InfoTip label="What Median overall means">
                Each member's overall score: on every measured job that finished in the last{' '}
                {gr.days} days, CPU, memory, GPU, I/O and the time limit are scored 0–100; the
                member's average on each is averaged into one score
                {weightsOrNull(gr.weights) ? `, counting each by its weight: ${weightWords(gr.weights)}` : ''}. Shown: the median member, and the
                middle half (25th to 75th percentile) when there are four or more. Below, how
                many rose, held or fell from their first week with jobs to their last (more
                than 5 points either way counts as a change).
              </InfoTip>
            </h3>
            <div className="mt-2 text-3xl"><Score value={o.median} /></div>
            <p className="mt-1 text-xs text-muted-foreground">
              across {plural(o.n, 'person', 'people')}
              {o.n >= 4 && ` · middle half ${Math.round(o.p25)}–${Math.round(o.p75)}`}
            </p>
            {trendLine(gr.trend) && <p className="mt-3 text-sm">{trendLine(gr.trend)}</p>}
          </div>

          <div className="rounded-lg border border-border bg-card p-4 space-y-3">
            <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
              By dimension (median)
              <InfoTip label="What the dimensions measure">
                For each measure, every member's average score on it, then the median over
                members (0–100). <b>CPU</b>: the share of the cores asked for that the job used.
                <b> Memory</b>: peak memory against what was asked. <b>Time</b>: run time
                against the time limit asked (about half to most of it is best; a timeout scores
                low). <b>I/O</b>: how much of the job's reading and writing went to network
                storage (NFS) instead of local disk. <b>GPU</b>: how busy its GPUs were. A
                measure counts only jobs it applies to, so it can rest on fewer people, as noted.
              </InfoTip>
            </h3>
            {DIM_ORDER.filter((d) => gr.dimensions?.[d]).map((d) => (
              <ScoreBar key={d} label={DIM_NAMES[d]} value={gr.dimensions[d].median}
                        note={gr.dimensions[d].n < gr.members_scored ? `${gr.dimensions[d].n} people` : null} />
            ))}
          </div>

          <div className="rounded-lg border border-border bg-card p-4">
            <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
              Most common to work on
              <InfoTip label="What Most common to work on counts">
                For each measure, how many scored members average below 65 on it (the line
                nomad draws for "needs work"). One member can count under several measures.
              </InfoTip>
            </h3>
            {(gr.issues || []).length === 0 ? (
              <p className="mt-2 text-sm text-muted-foreground">Nothing averages below 65 for anyone.</p>
            ) : (
              <ul className="mt-2 space-y-2">
                {gr.issues.slice(0, 3).map((i) => (
                  <li key={i.dimension} className="flex items-baseline justify-between text-sm">
                    <span>{DIM_NAMES[i.dimension] || i.dimension}</span>
                    <span className="text-xs text-muted-foreground">
                      {i.members} of {plural(gr.members_scored, 'member')}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {people.length > 0 && (
        <div className="rounded-lg border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-xs text-muted-foreground">
                <SortTh col="user_name" first="asc" {...sorting}>Member</SortTh>
                <th className="text-left px-4 py-2.5 font-medium">Sites</th>
                <SortTh col="jobs" right {...sorting}>Jobs</SortTh>
                <SortTh col="scored_jobs" right {...sorting}>Measured</SortTh>
                <SortTh col="overall" right first="asc" {...sorting}>Overall</SortTh>
                <SortTh col="weakest" first="asc" {...sorting}>Weakest</SortTh>
                {changes && (
                  <SortTh col="change" right {...sorting}
                          help="The member's overall score in their last week with measured jobs minus their first, in this window. Blank with fewer than two such weeks.">
                    Change
                  </SortTh>
                )}
              </tr>
            </thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.user_name} className="border-b border-border last:border-0 hover:bg-muted/30">
                  <td className="px-4 py-2.5">
                    <Link to={`/edu/trajectory?user=${encodeURIComponent(p.user_name)}`}
                          className="font-medium hover:text-brand-400">{p.user_name}</Link>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">{p.sites.join(', ')}</td>
                  <td className="px-4 py-2.5 text-right text-xs tabular-nums">{p.jobs.toLocaleString()}</td>
                  <td className="px-4 py-2.5 text-right text-xs tabular-nums">{p.scored_jobs.toLocaleString()}</td>
                  <td className="px-4 py-2.5 text-right"><Score value={p.overall} suffix={false} /></td>
                  <td className="px-4 py-2.5 text-xs">{p.weakest ? DIM_NAMES[p.weakest] : '—'}</td>
                  {changes && <td className="px-4 py-2.5 text-right"><Change value={p.change} /></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(gr.without_jobs || []).length > 0 && (
        <details className="rounded-lg border border-border bg-card px-4 py-3">
          <summary className="cursor-pointer text-sm text-muted-foreground">
            {plural(gr.without_jobs.length, 'member')} had no jobs to score in this period (none that completed,
            failed, timed out or ran out of memory)
          </summary>
          <p className="mt-2 text-xs text-muted-foreground">{gr.without_jobs.join(', ')}</p>
        </details>
      )}

      <p className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
        <Lock className="h-3 w-3" /> Individual results are shown to operators and administrators only.
      </p>
    </div>
  )
}

// Group reports live on Groups now (fix 66): a group's report opens under
// its row. Old links (?group=) open that group there, over the old page's
// 90 days.
export function EduReportsPage() {
  const [params] = useSearchParams()
  const next = new URLSearchParams({ days: '90' })
  for (const g of params.getAll('group').filter((x) => x.trim())) next.append('group', g)
  return <Navigate replace to={`/groups?${next}`} />
}

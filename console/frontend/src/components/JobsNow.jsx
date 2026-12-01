// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Jobs running and waiting now (fix 67), as each cluster last reported them:
// one person's (user), or everyone the caller may see (their own; a PI's
// labs' members' too; staff everyone's). On My jobs, The lab's jobs, Jobs,
// and a member's details on My lab and Labs. Home keeps its own list of the
// caller's jobs and shares the chips and the "as nomad last read" line.
import { Fragment, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ChevronRight, Loader2 } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { currentUser } from '@/lib/session'
import { InfoTip } from '@/components/common/InfoTip'
import { MachineName } from '@/components/common/MachineName'
import { q, jobLink, isRunning, ago, asked, timeNow, nodesOf } from '@/lib/jobs'
import { liveFit, TONE } from '@/lib/fit'

const TONES = {
  run: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
  wait: 'bg-amber-500/15 text-amber-800 dark:text-amber-200',
  bad: 'bg-red-500/15 text-red-700 dark:text-red-300',
  late: 'bg-orange-500/15 text-orange-800 dark:text-orange-200',
  ok: 'bg-muted text-foreground',
}
// On a phone (fix 157), only the job, its state and the arrow: the other
// columns would make the list, and a job opened under it, wider than the
// screen. What they say is in a line under the job's number.
const SIDE = 'hidden sm:table-cell'

// What a running job uses now (fix 87): cores busy above, memory at its
// peak so far below, from nomad 1.32's job_live; "—" where it isn't read.
function LiveCell({ j }) {
  const f = isRunning(j) ? liveFit(j.live, j) : null
  if (!f) return <td className={cn(SIDE, 'px-3 py-1.5 text-muted-foreground')} title={isRunning(j) && !j.live ? 'Not read at this cluster (nomad 1.32\'s job_live collector)' : undefined}>—</td>
  return (
    <td className={cn(SIDE, 'px-3 py-1 whitespace-nowrap leading-tight')}>
      <div className={cn(f.cores?.tone && TONE[f.cores.tone])} title={f.cores?.title}>{f.cores ? `${f.cores.text} cores` : '—'}</div>
      <div className={cn(f.mem?.tone ? TONE[f.mem.tone] : 'text-muted-foreground')} title={f.mem?.title}>{f.mem ? f.mem.text : '—'}</div>
    </td>
  )
}

export function Chip({ tone, children }) {
  return <span className={cn('inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold', TONES[tone])}>{children}</span>
}

export function Freshness({ sites }) {
  const names = Object.keys(sites || {})
  if (!names.length) return null
  return (
    <p className="text-xs text-muted-foreground">
      As nomad last read each cluster:{' '}
      {names.map((n, i) => {
        const s = sites[n]
        const a = ago(s.as_of)
        return (
          <span key={n}>
            {i ? ', ' : ''}{n} {a ? `${a} ago` : 'never'}
            {s.stale && <span className="text-amber-700 dark:text-amber-300"> (not reporting: these may have ended)</span>}
          </span>
        )
      })}.
    </p>
  )
}

// What the list asks for: the jobs page asks the same (fix 118), to know
// whether a job it opens is one of these.
export const nowUrl = (user = null) => `/jobs/now?${q({ user_name: user, limit: 200 })}`

// user: one person's; none: everyone the caller may see. show: rows before
// "Show all". onPick(job, event): what a row does (the jobs page opens it
// there); else it opens the job's page. title: a heading of its own (else
// none). isOpen(job) and detail(job): a job's details, under its row (fix
// 118); openRef: on that row.
export function JobsNow({ user = null, show = 10, onPick = null, title = null, empty = 'Nothing running or waiting now.',
                          isOpen = null, detail = null, openRef = undefined }) {
  const { data, loading, error } = useApi(nowUrl(user), { refreshInterval: 120000 })
  const [all, setAll] = useState(false)
  const navigate = useNavigate()
  const me = currentUser()?.username
  const jobs = data?.now || []
  const counts = data?.now_counts || { running: 0, waiting: 0 }
  const total = counts.running + counts.waiting
  const many = !user && (data?.whose !== 'visible' || new Set(jobs.map((j) => j.user_name)).size > 1 ||
                         jobs.some((j) => j.user_name && j.user_name !== me))
  const opened = (j) => Boolean(isOpen && detail && isOpen(j))
  // The open one past the first rows (opened from a link): all of them.
  const shown = all || jobs.slice(show).some(opened) ? jobs : jobs.slice(0, show)
  // In use now (fix 87): once a cluster here sends it (nomad 1.32's job_live)
  const live = jobs.some((j) => j.live)
  const now = new Date()
  // The phone's line under a job's number: whose, how long, where.
  const phoneLine = (j) => [many && j.user_name, timeNow(j, now),
                            j.site && (j.partition ? `${j.site} · ${j.partition}` : j.site)].filter(Boolean).join(' · ')
  const go = (e, j) => {
    if (e.target.closest('a, button')) return
    if (String(window.getSelection?.() || '').trim()) return
    if (onPick) { onPick(j, e); return }
    navigate(jobLink(j, { me, mine: (j.user_name || user) === me }))
  }
  const heading = title && (
    <div className="flex flex-wrap items-baseline gap-x-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {total > 0 && <span className="text-xs text-muted-foreground">{counts.running.toLocaleString()} running, {counts.waiting.toLocaleString()} waiting</span>}
      <InfoTip label="Where these come from">
        Jobs running and waiting, as nomad last read each cluster's queue (every few minutes, then brought
        to this server at the next sync). A job that ended since then still shows here until the next reading.
      </InfoTip>
    </div>
  )
  if (loading && !data) {
    return <div className="space-y-2">{heading}<p className="flex items-center text-xs text-muted-foreground"><Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" /> Jobs now…</p></div>
  }
  // Someone the caller may not see (a name typed into the address): nothing
  // here, as the list below shows nothing of theirs either.
  if (String(error || '').startsWith('HTTP 403')) return null
  if (error || data?.detail) {
    return <div className="space-y-2">{heading}<p className="text-xs text-destructive">Jobs now could not be loaded ({data?.detail || error}).</p></div>
  }
  return (
    <div className="space-y-2">
      {heading}
      {!jobs.length ? (
        <p className="text-xs text-muted-foreground">{empty}</p>
      ) : (
        // relative: the screen-reader words in the table stay within its box (not the page's width)
        <div className="relative overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-xs sm:min-w-[640px]">
            <thead className="bg-muted/40 text-left text-muted-foreground">
              <tr>
                <th className="px-3 py-1.5 font-medium">Job</th>
                {many && <th className={cn(SIDE, 'px-3 py-1.5 font-medium')}>User</th>}
                <th className={cn(SIDE, 'px-3 py-1.5 font-medium')}>Where</th>
                <th className="px-3 py-1.5 font-medium">State</th>
                <th className={cn(SIDE, 'px-3 py-1.5 font-medium')}>Time</th>
                <th className={cn(SIDE, 'px-3 py-1.5 font-medium')}>Asked for</th>
                {live && (
                  <th className={cn(SIDE, 'px-3 py-1.5 font-medium')}>
                    <span className="inline-flex items-center gap-1 whitespace-nowrap">In use now
                      <InfoTip label="What In use now means">
                        What each running job uses of what it asked for, from Slurm&apos;s own accounting of
                        running jobs (sstat), read at its cluster every few minutes: above, the cores it keeps
                        busy; below, the most memory it has held so far. Amber, once it has run half an hour:
                        under half the cores, or under a quarter of the memory. Red: near all the memory it
                        asked for. Each figure&apos;s tip says it in words. “—”: not read there.
                      </InfoTip>
                    </span>
                  </th>
                )}
                <th className="px-2 py-1.5"><span className="sr-only">Details</span></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((j) => (
                <Fragment key={`${j.site}:${j.job_id}:${j.submit_time ?? ''}`}>
                <tr onClick={(e) => go(e, j)} ref={opened(j) ? openRef : undefined}
                    aria-expanded={detail ? opened(j) : undefined}
                    className={cn('cursor-pointer border-t border-border align-top scroll-mt-2',
                                  opened(j) ? 'bg-brand-500/10' : 'hover:bg-muted/30')}>
                  <td className="px-3 py-1.5 max-sm:[overflow-wrap:anywhere]">
                    <Link to={jobLink(j, { me, mine: (j.user_name || user) === me })} onClick={(e) => { if (onPick) { e.preventDefault(); onPick(j, e) } }}
                          className="font-mono font-medium hover:underline">{j.job_id}</Link>
                    {j.job_name && <span className="ml-2 text-muted-foreground">{j.job_name}</span>}
                    <div className="text-[11px] text-muted-foreground sm:hidden">{phoneLine(j)}</div>
                  </td>
                  {many && <td className={cn(SIDE, 'px-3 py-1.5 font-mono')}>{j.user_name || '—'}</td>}
                  <td className={cn(SIDE, 'px-3 py-1.5')}>
                    {j.site ? <MachineName name={j.site} /> : '—'}{j.partition ? <span className="text-muted-foreground"> · {j.partition}</span> : ''}
                    {nodesOf(j) && <div className="max-w-[14rem] truncate font-mono text-[11px] text-muted-foreground" title={`On ${nodesOf(j)}`}>{nodesOf(j)}</div>}
                  </td>
                  <td className="px-3 py-1.5"><Chip tone={isRunning(j) ? 'run' : 'wait'}>{isRunning(j) ? 'Running' : 'Waiting'}</Chip></td>
                  <td className={cn(SIDE, 'px-3 py-1.5 text-muted-foreground')}>{timeNow(j, now)}</td>
                  <td className={cn(SIDE, 'px-3 py-1.5 text-muted-foreground')}>{asked(j) || '—'}</td>
                  {live && <LiveCell j={j} />}
                  <td className="px-2 py-1.5"><ChevronRight className={cn('h-3.5 w-3.5 text-muted-foreground transition-transform', opened(j) && 'rotate-90')} aria-hidden="true" /></td>
                </tr>
                {opened(j) && (
                  <tr className="border-t border-border">
                    <td colSpan={6 + (many ? 1 : 0) + (live ? 1 : 0)} className="p-0 text-sm [overflow-wrap:anywhere]">
                      {/* On a phone, as wide as the list and no wider: something wide in it scrolls in its own box (fix 157). */}
                      <div className="max-sm:w-0 max-sm:min-w-full">{detail(j)}</div>
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(jobs.length > show || total > jobs.length) && (
        <p className="text-xs text-muted-foreground">
          {!all && jobs.length > show && (
            <button type="button" onClick={() => setAll(true)} className="mr-2 text-brand-400 hover:underline">
              Show all {jobs.length.toLocaleString()}
            </button>
          )}
          {total > jobs.length && `The newest ${jobs.length} of ${total.toLocaleString()} are listed.`}
        </p>
      )}
      <Freshness sites={data?.sites} />
      {data?.old_records > 0 && (
        <p className="text-xs text-muted-foreground">
          {data.old_records} old record{data.old_records === 1 ? '' : 's'} of jobs Slurm no longer runs left out (waiting for over two months, or past their time limit).
        </p>
      )}
    </div>
  )
}

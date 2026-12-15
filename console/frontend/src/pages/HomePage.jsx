// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Me > Home (fix 54): your jobs running and waiting now, the ones that ended
// lately, and what is worth a look -- how you're doing, your storage, the
// clusters now. Only ever your own jobs (GET /api/home has no parameter
// naming anyone); a PI's lab and staff's views are elsewhere in the menu.
// Fix 97: each cluster with a gate is asked for your jobs as you open the
// page (GET /api/home/live), over what nomad last read.
// Fix 133: My clusters says on which clusters you have an account and how to
// get one where you don't (GET /api/home/accounts); someone with no jobs yet
// gets Getting started first; a PI (or a lab's research assistant) their
// lab, with this term's check of who is in it.
// Fix 137: staff see a line when a license has ended, ends within 30 days,
// or can't be read (GET /api/licenses), with the way to Licenses.
import { Fragment, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Home, Loader2, AlertTriangle, ChevronRight, KeyRound } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { useSubmitOpen, useTeam } from '@/hooks/useMenu'
import { cn } from '@/lib/utils'
import { currentUser, isStaff } from '@/lib/session'
import { homeLine } from '@/lib/licenses'
import { fmtSize } from '@/lib/storage'
import { Score } from '@/components/Scores'
import { issueChange } from '@/components/InsightCards'
import { InfoTip } from '@/components/common/InfoTip'
import { Chip, Freshness } from '@/components/JobsNow'
import { MachineJobsNow } from '@/components/MachineRuns'
import { LoginNodeNotice } from '@/components/LoginNodeCard'
import { mergeLive, liveNotes } from '@/lib/liveJobs'
import { accountWords, askFor, have, list, missing } from '@/lib/accounts'
import { homeLine as accountLine } from '@/lib/labAccounts'

import { q, jobLink, isRunning, ago, waitWords, asked, timeNow, outcome, endedWhat, nodesOf, groupEnded } from '@/lib/jobs'

function greeting(now = new Date()) {
  const h = now.getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

function Card({ title, to, link, children }) {
  return (
    <section className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4">
      <h2 className="text-sm font-semibold">{title}</h2>
      <div className="text-sm text-muted-foreground">{children}</div>
      {to && <Link to={to} className="mt-auto text-sm font-medium text-brand-400 hover:underline">{link}</Link>}
    </section>
  )
}

const memory = (mb) => (mb == null ? null : mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`)
const clock = (t) => {
  const d = t ? new Date(String(t).replace(' ', 'T')) : null
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : null
}

// Your RStudio and Jupyter sessions open now (fix 61), as each interactive
// server last reported them. Shown when there are some, or when you used one
// in the last two weeks (then "none open" is worth saying).
function SessionsNow({ data, now }) {
  const { data: me } = useApi('/edu/me')
  const sessions = data?.sessions || []
  if (!data?.sessions_monitored) return null
  if (!sessions.length && !me?.interactive) return null
  const servers = data.session_servers || {}
  const times = Object.values(servers).map(clock).filter(Boolean)
  return (
    <section aria-labelledby="sessions" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-x-3">
          <h2 id="sessions" className="text-lg font-semibold">My sessions now</h2>
          <InfoTip label="Where these come from">
            Your RStudio and Jupyter sessions open on the interactive servers, as nomad last read each
            server (every few minutes). Computing: using the processor at that reading; idle: open but
            not working. An idle session still holds its memory.
          </InfoTip>
        </div>
        <Link to="/me" className="text-sm font-medium text-brand-400 hover:underline">My week of sessions</Link>
      </div>
      {!sessions.length ? (
        <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">
          No RStudio or Jupyter session open now.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {sessions.map((x, i) => {
            const open = ago(x.start_time, now)
            const idle = Boolean(x.is_idle)
            return (
              <li key={`${x.server || x.server_id}:${x.session_type}:${x.start_time ?? i}`}
                  className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-sm">
                <span className="font-medium">{x.session_type}</span>
                {x.environment && <span className="font-mono text-xs text-muted-foreground">{x.environment}</span>}
                <span className="text-muted-foreground">
                  on {x.server || x.server_id}{open ? ` · open for ${open}` : ''}{memory(x.mem_mb) ? ` · ${memory(x.mem_mb)} held` : ''}
                </span>
                <span className="ml-auto"><Chip tone={idle ? 'ok' : 'run'}>{idle ? 'Idle' : 'Computing'}</Chip></span>
              </li>
            )
          })}
        </ul>
      )}
      {times.length > 0 && (
        <p className="text-xs text-muted-foreground">As read at {[...new Set(times)].join(', ')}.</p>
      )}
    </section>
  )
}

function HowCard() {
  const { data, loading } = useApi('/edu/me')
  const ins = data?.insights
  const first = (ins?.issues || [])[0]
  const change = first ? issueChange(first) : null
  return (
    <Card title="How I'm doing" to="/me" link="See how I'm doing">
      {loading && !data ? 'Loading…'
        : ins?.overall_score != null && ins?.job_count > 0 ? (
          <>
            Score <Score value={ins.overall_score} /> over {ins.job_count} measured job{ins.job_count === 1 ? '' : 's'}.
            {change ? <> Most likely to help: <span className="text-foreground">{change}</span>.</> : ' Nothing needs attention.'}
          </>
        ) : 'No measured jobs yet to score.'}
    </Card>
  )
}

function LoginNodeLately() {
  const { data } = useApi('/edu/me')
  return <LoginNodeNotice data={data?.login_node} />
}

function StorageCard() {
  const { data, loading } = useApi('/storage/me?days=30')
  const me = data?.me
  return (
    <Card title="My storage" to="/storage" link={me ? 'Which folders' : 'See my storage'}>
      {loading && !data ? 'Loading…'
        : me ? <>{fmtSize(me.total_bytes)} in all on the storage servers nomad reads.</>
          : 'No space of yours on the storage servers nomad reads.'}
    </Card>
  )
}

function load(s) {
  if (!s?.cpu) return null
  const busy = s.status !== 'ok' || s.cpu.allocated_pct == null ? 'not reporting now'
    : `${Math.round(s.cpu.allocated_pct)}% of cores handed out`
  const waiting = s.queue && !s.queue.stale && s.queue.pending
    ? ` · ${s.queue.pending.toLocaleString()} job${s.queue.pending === 1 ? '' : 's'} waiting` : ''
  return busy + waiting
}

// How to get an account, as a line with its link (fix 133).
function AskLine({ ask }) {
  const a = askFor(ask, useTeam())
  if (!a) return null
  return (
    <>{a.text}{a.to && <> <Link to={a.to} className="font-medium text-brand-400 hover:underline">{a.label}</Link></>}</>
  )
}

// Where your own account request stands (nomad 1.76.0), from My accounts:
// waiting for your PI, being made, not approved; nothing when there is
// nothing to say.
function MyAccountLine({ ask }) {
  const asked = ask?.how === 'self' || ask?.open > 0
  const { data } = useApi(asked ? '/v1/lab/accounts/mine' : null)
  const line = accountLine(data)
  if (!line || line.tone === 'ask') return null
  return (
    <p className={cn('mt-2', line.tone === 'no' ? 'text-orange-700 dark:text-orange-400' : '')}>
      {line.text}{' '}
      <Link to="/accounts" className="font-medium text-brand-400 hover:underline">Open My accounts</Link>
    </p>
  )
}

// My clusters (fix 133): each cluster this Console sends jobs to, whether you
// have an account there, and how busy it is; how to get an account where you
// have none. Without the accounts answer, the clusters as before.
// ``started``: Getting started is on the page and already offers the account,
// so the card doesn't offer it again.
function ClustersCard({ accounts, started = false }) {
  const { data, loading } = useApi('/v1/sites')
  const busy = Object.fromEntries((data?.sites || []).filter((s) => s.cpu).map((s) => [s.name, s]))
  const mine = accounts?.sites || []
  const rows = mine.length ? mine : Object.keys(busy).map((name) => ({ name }))
  const none = missing(accounts)
  return (
    <Card title="My clusters" to="/dashboard" link="See the overview">
      {loading && !data && !mine.length ? 'Loading…' : !rows.length ? 'No cluster is reporting.' : (
        <>
          <ul className="space-y-1">
            {rows.map((s) => (
              <li key={s.name}>
                <span className="font-medium text-foreground">{s.name}</span>{' '}
                {s.account === 'no' ? <span className="text-orange-700 dark:text-orange-400">{accountWords(s)}</span>
                  : <>{load(busy[s.name]) || (s.account ? accountWords(s) : 'not reporting now')}
                    {s.account === 'unknown' ? <span> · {accountWords(s)}</span> : null}</>}
              </li>
            ))}
          </ul>
          {none.length > 0 && <p className="mt-2">No account on {list(none)} yet.{started ? '' : ' '}{!started && <AskLine ask={accounts.ask} />}</p>}
          {!started && !none.length && !have(accounts).length && accounts?.ask?.how === 'self' && !accounts.ask.open && (
            <p className="mt-2"><AskLine ask={accounts.ask} /></p>
          )}
          <MyAccountLine ask={accounts?.ask} />
          {mine.length > 0 && (
            <InfoTip label="How nomad knows">
              Where a cluster can be asked from here, it is asked as you. Elsewhere, nomad knows of your account
              once you have run a job or logged in there: one it hasn't seen you on may still have one for you.
            </InfoTip>
          )}
        </>
      )}
    </Card>
  )
}

// Getting started (fix 133): for someone with no jobs yet, the first steps.
function GettingStarted({ accounts, submitOpen }) {
  const team = useTeam()
  const yes = have(accounts)
  const no = missing(accounts)
  return (
    <section aria-labelledby="start" className="space-y-2 rounded-lg border border-brand-500/40 bg-brand-500/5 p-4">
      <h2 id="start" className="text-lg font-semibold">Getting started</h2>
      <ol className="list-decimal space-y-1.5 pl-5 text-sm text-muted-foreground">
        <li>
          {yes.length ? <>You can send jobs to <span className="text-foreground">{list(yes)}</span>.</>
            : <>nomad hasn't seen an account of yours on a cluster yet: you'll see it here once you've logged in or run a job there.</>}
          {no.length > 0 && <> No account on {list(no)} yet. <AskLine ask={accounts.ask} /></>}
          {!no.length && !yes.length && accounts?.ask?.how === 'self' && !accounts.ask.open && <> <AskLine ask={accounts.ask} /></>}
        </li>
        <li>
          {submitOpen
            ? <>Send a job from <Link to="/submit" className="font-medium text-brand-400 hover:underline">Submit a job</Link>: you write it from a form, and it goes as you.</>
            : <>Send a job with sbatch on the cluster, as usual.</>}
          {' '}Once it runs, it shows here: how it did, and what to ask for next time.
        </li>
        <li>
          The <Link to="/guide" className="font-medium text-brand-400 hover:underline">short guide</Link> says what each page is for.
        </li>
        <li>
          Questions? <Link to="/help?from=/home" className="font-medium text-brand-400 hover:underline">Ask {team}</Link>: it comes back here and by email.
        </li>
      </ol>
    </section>
  )
}

const day = (t) => {
  const d = t ? new Date(String(t).replace(' ', 'T')) : null
  return d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString([], { month: 'short', day: 'numeric' }) : null
}

// My lab (fix 133): for a PI or a lab's research assistant, their lab first,
// and this term's check of who is in it while it is open.
function MyLabCard() {
  const { data: scope } = useApi('/diagnostics/scope')
  const labs = scope && !scope.staff ? (scope.labs || []) : []
  const { data: check } = useApi(scope && !scope.staff && (scope.led || []).length ? '/v1/lab/check' : null)
  if (!labs.length) return null
  const rounds = check?.on ? (check.labs || []) : []
  return (
    <section aria-labelledby="mylab" className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-4">
      <div className="min-w-0 flex-1 space-y-1">
        <h2 id="mylab" className="text-sm font-semibold">My lab: {list(labs)}</h2>
        <p className="text-sm text-muted-foreground">
          {scope.people ? `${scope.people} ${scope.people === 1 ? 'person' : 'people'}` : 'No members found yet'}
          {scope.workstations ? ` · ${scope.workstations} workstation${scope.workstations === 1 ? '' : 's'}` : ''}
          {scope.storage ? ` · ${scope.storage} storage server${scope.storage === 1 ? '' : 's'}` : ''}.
          {' '}Its people's jobs and waits, its share of each cluster, and who is in it.
        </p>
        {rounds.map((r) => (
          <p key={r.lab} className="text-sm text-muted-foreground">
            {r.submitted
              ? <>This term's check of who is in {r.name || 'the lab'}: sent{day(r.submitted.at) ? ` ${day(r.submitted.at)}` : ''}. Thank you.</>
              : <>This term's check of who is in {r.name || 'the lab'}: <span className="text-foreground">{r.answered} of {r.asked}</span> answered{day(r.closes) ? `, open until ${day(r.closes)}` : ''}.</>}
          </p>
        ))}
      </div>
      <Link to="/lab" className="rounded-md border border-border bg-background px-3 py-2 text-sm font-medium hover:bg-accent">
        Open My lab
      </Link>
    </section>
  )
}

// Licenses (fix 137): for staff, the most pressing, and how many more; nothing when all is well.
function LicensesLine() {
  const staff = isStaff()
  const { data } = useApi(staff ? '/licenses' : null)
  const line = staff && data?.available ? homeLine(data) : null
  if (!line) return null
  const tone = line.tone === 'bad' ? 'border-red-500/50 bg-red-500/10' : 'border-amber-500/50 bg-amber-500/10'
  return (
    <section aria-label="Licenses" className={cn('flex flex-wrap items-center gap-3 rounded-lg border p-4', tone)}>
      <KeyRound className="h-5 w-5 shrink-0" aria-hidden="true" />
      <p className="min-w-0 flex-1 text-sm">
        <span className="font-semibold">License: {line.text}.</span>
        {line.more > 0 ? ` And ${line.more} more to look at.` : ''}
      </p>
      <Link to="/licenses" className="rounded-md border border-border bg-background px-3 py-2 text-sm font-medium hover:bg-accent">
        Open Licenses
      </Link>
    </section>
  )
}

// One job that ended lately: its number and name, how it ended, what it
// used, and the links. ``runs``: the "6 runs" button of a group;
// ``inner``: one of a group's other runs, shown under it.
function EndedRow({ j, now, me, submitOpen, onOpen, runs, inner }) {
  const o = outcome(j)
  return (
    <li onClick={(e) => onOpen(e, j)} onAuxClick={(e) => onOpen(e, j)}
        className={cn('flex cursor-pointer flex-col gap-1 px-3 py-2.5 text-sm hover:bg-muted/30 sm:flex-row sm:items-center sm:gap-4',
                      inner && 'bg-muted/20 pl-8')}>
      <div className={cn('flex flex-wrap items-center gap-x-3 gap-y-1 sm:shrink-0', inner ? 'sm:w-[18.75rem]' : 'sm:w-80')}>
        <Link to={jobLink(j, { me, mine: true })} className="font-mono font-medium hover:underline">{j.job_id}</Link>
        {j.job_name && <span className="text-muted-foreground">{j.job_name}</span>}
        <span className="ml-auto sm:ml-0"><Chip tone={o.tone}>{o.word}</Chip></span>
        {runs}
      </div>
      <p className="min-w-0 text-muted-foreground sm:flex-1">
        {endedWhat(j)}{ago(j.end_time, now) ? ` Ended ${ago(j.end_time, now)} ago on ${j.site}.` : ''}
      </p>
      <div className="flex gap-4 self-start sm:self-auto">
        <Link to={jobLink(j, { me, mine: true })} className="font-medium text-brand-400 hover:underline">Why?</Link>
        {/* Sized again from how it ran, then sent as you (fix 75), where Submit is open to them (fix 122). */}
        {submitOpen && <Link to={`/submit?${q({ site: j.site, again: j.job_id })}`} className="font-medium text-brand-400 hover:underline">Run it again</Link>}
      </div>
    </li>
  )
}

export function HomePage() {
  // Asked again every two minutes while open: nomad reads the queues every few.
  const { data, loading, error } = useApi('/home', { refreshInterval: 120000 })
  // Live (fix 97): each cluster's queue asked as you, every minute while open.
  const { data: live } = useApi('/home/live', { refreshInterval: 60000 })
  // Fix 133: on which clusters you have an account (the gates' answers are the live list's, kept a while).
  const { data: accounts } = useApi('/home/accounts')
  const submitOpen = useSubmitOpen()
  const me = currentUser()?.username || data?.user
  // Which group of runs under Ended lately shows its other runs (its first job's key).
  const [openRuns, setOpenRuns] = useState(null)
  // A job's row opens its details on My jobs, as picking it there does
  // (fix 56); its number is the link for the keyboard. Not when text was
  // being selected; Ctrl, Cmd or the middle button open a new tab, as on a link.
  const navigate = useNavigate()
  // A job nomad hasn't read yet (fix 97: only in the cluster's answer just now) has no page yet.
  const unread = (j) => Boolean(j.now_live && !j.submit_time)
  const open = (e, j) => {
    if (unread(j)) return
    if (e.target.closest('a, button')) return
    if (e.type === 'auxclick' && e.button !== 1) return
    if (String(window.getSelection?.() || '').trim()) return
    const to = jobLink(j, { me, mine: true })
    if (e.ctrlKey || e.metaKey || e.button === 1) { window.open(to, '_blank', 'noopener'); return }
    navigate(to)
  }
  const rowKey = (j) => `${j.site}:${j.job_id}:${j.submit_time ?? ''}`
  const now = new Date()
  const merged = mergeLive(data?.now || [], live, now)
  const isLive = merged.live.length > 0
  const jobs = isLive ? merged.shown : (data?.now || [])
  const done = data?.finished || []
  const counts = isLive ? merged.counts : (data?.now_counts || { running: 0, waiting: 0 })
  const shown = jobs.length
  const total = counts.running + counts.waiting
  // "As nomad last read": only the clusters not asked just now.
  const readSites = Object.fromEntries(Object.entries(data?.sites || {}).filter(([n]) => !merged.live.includes(n)))
  // Worth a look: the newest job that ran out of memory or time.
  const look = done.find((j) => ['Ran out of memory', 'Hit its time limit'].includes(outcome(j).word))
  // Nothing of yours yet, now or lately (fix 133): the first steps come first.
  const newcomer = Boolean(data) && !error && !jobs.length && !done.length

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-3">
          <Home className="h-6 w-6 text-brand-500" aria-hidden="true" />
          <h1 className="text-2xl font-semibold tracking-tight">{greeting(now)}</h1>
        </div>
        <p className="text-sm text-muted-foreground">Your jobs and sessions now, what ended lately, and what is worth a look.</p>
      </div>

      {error && (
        <p className="flex items-center gap-2 text-sm text-destructive">
          <AlertTriangle className="h-4 w-4" aria-hidden="true" /> Your jobs could not be loaded ({error}). Try again in a minute.
        </p>
      )}

      <LicensesLine />

      <MyLabCard />

      {newcomer && <GettingStarted accounts={accounts} submitOpen={submitOpen} />}

      {look && (
        <section aria-label="Worth a look" className="flex flex-wrap items-center gap-3 rounded-lg border border-orange-500/40 bg-orange-500/10 p-4">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold">
              Job {look.job_id}{look.job_name ? ` (${look.job_name})` : ''} {outcome(look).word.toLowerCase()}
              {ago(look.end_time, now) ? ` ${ago(look.end_time, now)} ago` : ''}.
            </p>
            <p className="text-sm text-muted-foreground">{endedWhat(look)} Its page says what to ask for next time.</p>
          </div>
          <Link to={jobLink(look, { me, mine: true })} className="rounded-md border border-border bg-background px-3 py-2 text-sm font-medium hover:bg-accent">
            See why
          </Link>
        </section>
      )}

      <section aria-labelledby="now" className="space-y-3">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 id="now" className="text-lg font-semibold">My jobs now</h2>
          <InfoTip label="Where these come from">
            Your jobs running and waiting. Where a cluster can be asked from here, its queue is asked for your
            jobs as you open this page (and every minute while it is open), as you. Elsewhere, as nomad last read
            each cluster's queue (every few minutes, brought here every five): a job that ended since then still
            shows until the next reading.
          </InfoTip>
        </div>
        {loading && !data ? (
          <p className="flex items-center text-sm text-muted-foreground"><Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading…</p>
        ) : !jobs.length ? (
          <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">Nothing running or waiting now.</p>
        ) : (
          <>
          {/* On a phone, one card per job; a table from 640 px up. */}
          <ul className="divide-y divide-border rounded-lg border border-border sm:hidden">
            {jobs.map((j) => (
              <li key={rowKey(j)} onClick={(e) => open(e, j)} onAuxClick={(e) => open(e, j)}
                  className="cursor-pointer space-y-1 px-3 py-2.5 text-sm hover:bg-muted/30">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  {unread(j) ? <span className="font-mono font-medium" title="nomad hasn't read this job yet: its page comes within a few minutes">{j.job_id}</span>
                    : <Link to={jobLink(j, { me, mine: true })} className="font-mono font-medium hover:underline">{j.job_id}</Link>}
                  {j.job_name && <span className="text-muted-foreground">{j.job_name}</span>}
                  <span className="ml-auto"><Chip tone={isRunning(j) ? 'run' : 'wait'}>{isRunning(j) ? 'Running' : 'Waiting'}</Chip></span>
                </div>
                <p className="text-muted-foreground">{j.site}{j.partition ? ` · ${j.partition}` : ''}{nodesOf(j) ? ` · on ${nodesOf(j)}` : ''} · {timeNow(j, now)}</p>
                {asked(j) && <p className="text-muted-foreground">Asked for {asked(j)}</p>}
              </li>
            ))}
          </ul>
          <div className="hidden overflow-x-auto rounded-lg border border-border sm:block">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">Job</th>
                  <th className="px-3 py-2 font-medium">Where</th>
                  <th className="px-3 py-2 font-medium">State</th>
                  <th className="px-3 py-2 font-medium">Time</th>
                  <th className="px-3 py-2 font-medium">Asked for</th>
                  <th className="px-2 py-2"><span className="sr-only">Details</span></th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={rowKey(j)} onClick={(e) => open(e, j)} onAuxClick={(e) => open(e, j)}
                      className="cursor-pointer border-t border-border align-top hover:bg-muted/30">
                    <td className="px-3 py-2.5">
                      {unread(j) ? <span className="font-mono font-medium" title="nomad hasn't read this job yet: its page comes within a few minutes">{j.job_id}</span>
                    : <Link to={jobLink(j, { me, mine: true })} className="font-mono font-medium hover:underline">{j.job_id}</Link>}
                      {j.job_name && <span className="ml-2 text-muted-foreground">{j.job_name}</span>}
                    </td>
                    <td className="px-3 py-2.5">
                      {j.site}{j.partition ? <span className="text-muted-foreground"> · {j.partition}</span> : ''}
                      {nodesOf(j) && <div className="max-w-[16rem] truncate font-mono text-xs text-muted-foreground" title={`On ${nodesOf(j)}`}>{nodesOf(j)}</div>}
                    </td>
                    <td className="px-3 py-2.5">
                      <Chip tone={isRunning(j) ? 'run' : 'wait'}>{isRunning(j) ? 'Running' : 'Waiting'}</Chip>
                    </td>
                    <td className="px-3 py-2.5 text-muted-foreground">{timeNow(j, now)}</td>
                    <td className="px-3 py-2.5 text-muted-foreground">{asked(j) || '—'}</td>
                    <td className="px-2 py-2.5"><ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden="true" /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
        {total > shown && (
          <p className="text-xs text-muted-foreground">
            The newest {shown} of {total.toLocaleString()}: {counts.running.toLocaleString()} running, {counts.waiting.toLocaleString()} waiting.
          </p>
        )}
        {liveNotes(merged).map((line) => <p key={line} className="text-xs text-muted-foreground">{line}</p>)}
        <Freshness sites={readSites} />
        {data?.old_records > 0 && (
          <p className="text-xs text-muted-foreground">
            {data.old_records} old record{data.old_records === 1 ? '' : 's'} of jobs Slurm no longer runs left out (waiting for over two months, or past their time limit).
          </p>
        )}
      </section>

      {/* Fix 148: jobs you started on a lab machine from Submit a job lately (nothing when there are none). */}
      <MachineJobsNow />

      <SessionsNow data={data} now={now} />

      {/* Heavy use of a login node this week (fix 95): a line, and the way to My activity. */}
      <LoginNodeLately />

      <section aria-labelledby="done" className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="done" className="text-lg font-semibold">Ended lately</h2>
          {me && <Link to={`/edu/explain?${q({ user_name: me })}`} className="text-sm font-medium text-brand-400 hover:underline">All my jobs</Link>}
        </div>
        {loading && !data ? null : !done.length ? (
          <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">None of your jobs submitted in the last {data?.finished_days ?? 90} days has ended yet.</p>
        ) : (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {/* Runs of one job that ended the same way, one after another: one
                line, "6 runs", its others under it on asking (the page rules). */}
            {groupEnded(done).map((g) => {
              const key = rowKey(g[0])
              const many = g.length > 1
              const shown = many && openRuns === key
              return (
                <Fragment key={key}>
                  <EndedRow j={g[0]} now={now} me={me} submitOpen={submitOpen} onOpen={open}
                            runs={many ? (
                              <button type="button" aria-expanded={shown} onClick={() => setOpenRuns(shown ? null : key)}
                                      className="inline-flex items-center gap-0.5 rounded border border-border px-1.5 text-xs text-muted-foreground hover:bg-muted/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500"
                                      title={shown ? 'Hide the other runs' : `This job's last ${g.length} runs ended the same way: show the other ${g.length - 1}`}>
                                {g.length} runs <ChevronRight className={cn('h-3 w-3 transition-transform', shown && 'rotate-90')} aria-hidden="true" />
                              </button>
                            ) : null} />
                  {shown && g.slice(1).map((j) => (
                    <EndedRow key={rowKey(j)} j={j} now={now} me={me} submitOpen={submitOpen} onOpen={open} inner />
                  ))}
                </Fragment>
              )
            })}
          </ul>
        )}
      </section>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <HowCard />
        <StorageCard />
        <ClustersCard accounts={accounts} started={newcomer} />
      </div>
    </div>
  )
}

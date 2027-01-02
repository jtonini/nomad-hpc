import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { Route as RouteIcon, Loader2, AlertTriangle, Users, Search } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InlineDetail, LOADING, reveal, useRevealOnLoad, useWide } from '@/hooks/useWide'
import { currentUser, isStaff } from '@/lib/session'
import { IssueList } from '@/components/InsightCards'
import { WeekChart } from '@/components/WeekChart'
import {
  Score, ScoreBar, Change, changeWords, scoreLevel, DIM_NAMES, DIM_ORDER, MAIN_DIMS, day, plural,
} from '@/components/Scores'
import { InfoTip } from '@/components/common/InfoTip'
import { DIM_HELP, ISSUES_HELP, dimsOverWindowHelp, overallHelp } from '@/lib/help'
import { countsLess, weightWords, weightsOrNull } from '@/lib/flaggedJobs'
import { ViewAsButton } from '@/components/common/ViewAsButton'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

// One person, whole (fix 121): their score and each dimension's with its
// change, what to change with the jobs it rests on, and week by week once
// there are enough weeks. A PI opens a member here, staff anyone; a person's
// own record is How I'm doing. The list and the page read the same numbers
// (nomad scores everyone's measured jobs once per sync), so a line in the
// list and the page it opens cannot disagree.


function Person({ name, onReady }) {
  const [viewError, setViewError] = useState(null)
  const detail = useApi(`/edu/trajectory?user_name=${encodeURIComponent(name)}`)
  const insights = useApi(`/edu/insights?user_name=${encodeURIComponent(name)}`)
  // Tell the page when this person's page is drawn (to scroll to it on a phone).
  useEffect(() => {
    if (!detail.loading && (detail.data || detail.error)) onReady?.(name)
  }, [detail.loading, detail.data, detail.error])

  if (detail.loading) {
    return <div className="flex items-center gap-2 text-muted-foreground p-8 justify-center"><Loader2 className="h-4 w-4 animate-spin" /></div>
  }
  if (detail.error) {
    return <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">{detail.error}</div>
  }

  const p = detail.data?.person
  const traj = detail.data?.trajectory
  const days = detail.data?.days
  if (!p) {
    // Someone with an account on the clusters and no finished job lately (1.98.0: found by Find)
    return (
      <div className="space-y-2 rounded-lg border border-border bg-card p-8 text-center text-sm text-muted-foreground">
        <p>{name} has no finished jobs in the last {days} days.</p>
        <p className="flex flex-wrap items-center justify-center gap-3">
          <ViewAsButton user={name} admin={detail.data?.admin} to="/home" onError={setViewError}>View as {name}</ViewAsButton>
          <Link to={`/edu/explain?${new URLSearchParams({ user_name: name })}`} className="text-brand-400 hover:underline">all of {name}'s jobs</Link>
        </p>
        {viewError && <p className="text-xs text-destructive">{viewError}</p>}
      </div>
    )
  }

  // Cores and memory first, as on How I'm doing (fix 121); then the rest.
  const dims = [...MAIN_DIMS, ...DIM_ORDER.filter((d) => !MAIN_DIMS.includes(d))]
    .filter((d) => p.dimensions?.[d] != null)
  const issues = insights.data?.issues || []
  const mine = p.user_name === currentUser()?.username

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-border bg-card p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-medium">{p.user_name}</h2>
              {/* The Console as they see it, from their Home (fix 66): an administrator, read only */}
              <ViewAsButton user={p.user_name} admin={detail.data?.admin} to="/home" onError={setViewError}>View as {p.user_name}</ViewAsButton>
            </div>
            <p className="text-xs text-muted-foreground">
              {plural(p.jobs, 'job')} in the last {days} days, {p.scored_jobs.toLocaleString()} measured
              {p.sites.length > 0 && ` · ${p.sites.join(', ')}`}
              {p.last_job && ` · last job ${day(p.last_job)}`}
              {' · '}<Link to={`/edu/explain?${new URLSearchParams({ user_name: name })}`} className="text-brand-400 hover:underline">
                {mine ? 'all my jobs' : `all of ${name}'s jobs`}
              </Link>
            </p>
            {viewError && <p className="mt-1 text-xs text-destructive">{viewError}</p>}
          </div>
          <div className="text-right">
            <div className="flex items-center justify-end gap-1.5 text-2xl">
              <Score value={p.overall} />
              <InfoTip label="What the overall score means">{overallHelp(days, detail.data?.weights)}</InfoTip>
            </div>
            <div className="text-xs text-muted-foreground">
              {p.overall != null ? `${scoreLevel(p.overall)} · ${changeWords(p.change)}` : 'No measured jobs to score'}
            </div>
          </div>
        </div>
      </div>

      {dims.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-4 space-y-3">
          <h3 className="flex items-center gap-1 text-sm font-medium">
            Over the last {days} days
            <InfoTip label="What these averages and changes are">{dimsOverWindowHelp(days)}</InfoTip>
          </h3>
          {dims.map((d) => (
            <ScoreBar key={d} label={DIM_NAMES[d]} value={p.dimensions[d]} help={DIM_HELP[d]}
                      change={traj?.improvement?.[d] ?? null} />
          ))}
        </div>
      )}

      {/* What would help, whole (fix 121): each change with its reasoning and the
          jobs it rests on, as on How I'm doing; the What would help tab is gone. */}
      <div className="space-y-3">
        {/* Headed only when there is something to change; the time limit and I/O
            come under their own "Also worth a look" (IssueList). */}
        {(insights.loading || issues.length === 0 || issues.some((i) => !countsLess(i))) && (
          <h3 className="flex items-center gap-1 text-lg font-semibold">
            What to change
            <InfoTip label="How these are chosen">{ISSUES_HELP}</InfoTip>
          </h3>
        )}
        {insights.loading ? (
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
        ) : issues.length > 0 ? (
          <IssueList issues={issues} weights={insights.data?.weights} viewer={{ me: currentUser()?.username, mine }} />
        ) : (
          <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4 text-sm text-muted-foreground">
            Nothing needs attention: in {mine ? 'your' : `${name}'s`} measured jobs, no dimension falls short in most of them.
          </p>
        )}
      </div>

      <WeekChart traj={traj} dims={dims} days={days} />
    </div>
  )
}

export function EduTrajectoryPage() {
  const { data, loading, error } = useApi('/edu/trajectory')
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState('')
  // Tab (1.81.1) finishes a name from the list.
  const findBox = useRef(null)
  const findTab = useTabComplete((t) => completeFrom((data?.users || []).map((u) => u.user_name), t), setFilter)
  const users = data?.users || []
  const me = currentUser()?.username
  const selected = params.get('user')
  const staff = isStaff()
  const select = (name) => setParams({ user: name })
  // Closed on a phone (tapping the open name again): not opened again by itself.
  const closed = useRef(false)

  // Open on the person's own record. A viewer's list is just themselves, and
  // making them click their own name first is a step with no purpose. A PI
  // picks a member (fix 121): their own record is How I'm doing.
  useEffect(() => {
    if (selected || !users.length || closed.current) return
    const own = users.find((u) => u.user_name === me)
    if (own && (staff || users.length === 1)) setParams({ user: own.user_name }, { replace: true })
    else if (users.length === 1) setParams({ user: users[0].user_name }, { replace: true })
  }, [users.length, me, selected])

  const shown = useMemo(
    () => users.filter((u) => u.user_name.toLowerCase().includes(filter.trim().toLowerCase())),
    [users, filter],
  )
  // Staff (1.98.0): Find reaches anyone with an account on the clusters (the
  // groups NØMAÐ reads on each), not only those with finished jobs lately.
  const needle = filter.trim().toLowerCase()
  const [others, setOthers] = useState([])
  useEffect(() => {
    if (!staff || needle.length < 2) { setOthers([]); return undefined }
    let live = true
    const t = setTimeout(() => {
      fetch(`/api/search?q=${encodeURIComponent(needle)}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (!live || !d) return
          const listed = new Set(users.map((u) => u.user_name.toLowerCase()))
          const found = ((d.groups || []).find((g) => g.kind === 'person')?.items || []).map((x) => x.user)
          setOthers([...new Set(found.filter((n) => n && !listed.has(String(n).toLowerCase())))])
        })
        .catch(() => {})
    }, 250)
    return () => { live = false; clearTimeout(t) }
  }, [needle, staff, users.length])
  // The list earns its space only when there is someone else in it.
  const showList = users.length > 1
  const wide = useWide()
  const [readyFor, setReadyFor] = useState(null)
  // Opened from a link (?user=): on a phone, scrolled to once drawn.
  const [selRef, ask] = useRevealOnLoad(readyFor === selected ? selected : LOADING, wide,
                                        !!params.get('user'))
  const pick = (name, e) => {
    if (!wide && selected === name) { closed.current = true; setParams({}); return }
    ask()
    select(name)
    if (!wide) reveal(e.currentTarget)
  }

  // Someone's own record is How I'm doing, but for staff (fix 121): one page
  // with all Over time and What would help showed.
  if (!staff && selected && selected === me) return <Navigate to="/me" replace />

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  return (
    <div className="space-y-6">
      <div>
        <div className="flex items-center gap-3">
          <RouteIcon className="h-6 w-6 text-brand-500" />
          <h1 className="text-2xl font-semibold tracking-tight">{staff ? 'People over time' : 'How your members are doing'}</h1>
        </div>
        {showList && (
          <p className="mt-1 text-sm text-muted-foreground">
            {plural(users.length, 'person', 'people')} with finished jobs in the last {data?.days} days
          </p>
        )}
      </div>

      {users.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm text-muted-foreground">
            {data?.scoped
              ? `You have no finished jobs in the last ${data?.days} days.`
              : `No one has finished jobs in the last ${data?.days} days.`}
          </p>
        </div>
      ) : (
        <div className="grid lg:grid-cols-4 gap-4">
          {showList && (
            <div className="rounded-lg border border-border bg-card overflow-hidden self-start">
              <div className="px-4 py-3 border-b border-border bg-muted/50 space-y-2">
                <h3 className="text-xs font-medium text-muted-foreground flex items-center gap-2">
                  <Users className="h-3.5 w-3.5" /> People
                  <InfoTip label="What the list shows">
                    Each person with jobs that finished in the last {data?.days} days: their overall
                    score{weightsOrNull(data?.weights) ? ` (${weightWords(data.weights)})` : ''}, how many
                    of their jobs NØMAÐ measured, and the change from their first week with measured
                    jobs to their last. Click a name for the details.
                  </InfoTip>
                </h3>
                {(users.length > 8 || staff) && (
                  <label className="flex items-center gap-2 rounded-md border border-border bg-background px-2 py-1">
                    <Search className="h-3.5 w-3.5 text-muted-foreground" />
                    <input ref={findBox} value={filter} onChange={(e) => { setFilter(e.target.value); findTab.clear() }}
                           onKeyDown={findTab.onKeyDown} placeholder={staff ? 'Find anyone on the clusters' : 'Find'}
                           aria-label="Find a person (Tab finishes a name)"
                           className="w-full bg-transparent text-xs outline-none" />
                  </label>
                )}
                {users.length > 8 && (
                  <TabChoices tab={findTab} input={findBox} />
                )}
              </div>
              <div className="divide-y divide-border lg:max-h-[640px] lg:overflow-y-auto">
                {shown.map((u) => (
                  <Fragment key={u.user_name}>
                  <button
                    ref={selected === u.user_name ? selRef : undefined}
                    onClick={(e) => pick(u.user_name, e)}
                    aria-expanded={wide ? undefined : selected === u.user_name}
                    className={cn('w-full text-left px-4 py-2.5 transition-colors scroll-mt-2',
                      selected === u.user_name ? 'bg-brand-500/10' : 'hover:bg-muted/30')}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">{u.user_name}</span>
                      <Score value={u.overall} suffix={false} className="text-xs" />
                    </div>
                    <div className="flex items-center justify-between text-xs text-muted-foreground mt-0.5">
                      <span>{u.scored_jobs.toLocaleString()} of {plural(u.jobs, 'job')} measured</span>
                      <Change value={u.change} className="text-xs" />
                    </div>
                  </button>
                  {!wide && selected === u.user_name && (
                    <InlineDetail><Person key={selected} name={selected} onReady={setReadyFor} /></InlineDetail>
                  )}
                  </Fragment>
                ))}
                {others.length > 0 && (
                  <div className="px-4 pt-2.5 pb-1 text-[12px] font-medium text-muted-foreground">
                    On the clusters, no finished jobs in the last {data?.days} days
                  </div>
                )}
                {others.map((n) => (
                  <Fragment key={`other:${n}`}>
                    <button ref={selected === n ? selRef : undefined} onClick={(e) => pick(n, e)}
                            aria-expanded={wide ? undefined : selected === n}
                            className={cn('w-full text-left px-4 py-2 text-sm transition-colors scroll-mt-2',
                              selected === n ? 'bg-brand-500/10' : 'hover:bg-muted/30')}>
                      {n}
                    </button>
                    {!wide && selected === n && (
                      <InlineDetail><Person key={selected} name={selected} onReady={setReadyFor} /></InlineDetail>
                    )}
                  </Fragment>
                ))}
              </div>
            </div>
          )}

          {(wide || !showList) && (
          <div className={cn(showList ? 'lg:col-span-3' : 'lg:col-span-4')}>
            {selected ? <Person key={selected} name={selected} onReady={setReadyFor} /> : (
              <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">
                {staff ? 'Pick someone to see how they are doing' : 'Pick a member to see how they are doing'}
              </div>
            )}
          </div>
          )}
        </div>
      )}
    </div>
  )
}

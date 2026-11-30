import { Fragment, useState, useEffect } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import {
  Lightbulb, Loader2, AlertTriangle, Users, ArrowUpCircle,
  CheckCircle2, AlertCircle, Copy, Check, Server, Clock, HardDrive,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { InlineDetail, LOADING, reveal, useRevealOnLoad, useWide } from '@/hooks/useWide'
import { VerdictCard, DimensionCard, CountsLessHeading } from '@/components/InsightCards'
import { countsLess, weightWords, weightsOrNull } from '@/lib/flaggedJobs'
import { currentUser, isStaff } from '@/lib/session'
import { InfoTip } from '@/components/common/InfoTip'
import { ISSUES_HELP, overallHelp } from '@/lib/help'

const DIM_NAMES = { cpu: 'CPU', memory: 'Memory', time: 'Time limit', io: 'I/O', gpu: 'GPU' }

// What would help is staff's Recommendations since fix 121; for everyone else
// it is on How I'm doing (their own) and on a member's page (a PI's lab).
export function RecommendationsPage() {
  const [params] = useSearchParams()
  const asked = params.get('user')
  if (isStaff()) return <StaffRecommendations />
  const me = currentUser()?.username
  return <Navigate replace to={asked && asked !== me ? `/edu/trajectory?${new URLSearchParams({ user: asked })}` : '/me'} />
}

function StaffRecommendations() {
  // ?user=name opens that person (fix 53: Trajectory links here), when the
  // list, which the server holds to whom the viewer may see, has them.
  const [params, setParams] = useSearchParams()
  const asked = params.get('user')
  const [selectedUser, setSelectedUserState] = useState(null)
  const setSelectedUser = (name) => {
    setSelectedUserState(name)
    if ((params.get('user') || null) !== (name || null)) {
      const next = new URLSearchParams(params)
      if (name) next.set('user', name)
      else next.delete('user')
      setParams(next, { replace: true })
    }
  }
  const { data, loading, error } = useApi('/edu/insights')
  const detail = useApi(selectedUser ? `/edu/insights?user_name=${encodeURIComponent(selectedUser)}` : null, { enabled: !!selectedUser })
  const users = data?.users || []
  const me = currentUser()?.username
  const askedListed = !!asked && users.some((u) => u.user_name === asked)
  // Open on the person asked for, else the person's own record. A viewer's
  // list is just themselves, and making them click their own name first is
  // a step with no purpose.
  useEffect(() => {
    if (selectedUser || !users.length) return
    const own = users.find((u) => u.user_name === me)
    if (askedListed) setSelectedUser(asked)
    else if (own) setSelectedUser(own.user_name)
    else if (users.length === 1) setSelectedUser(users[0].user_name)
  }, [users.length, me, selectedUser, askedListed])
  // The list earns its space only when there is someone else in it.
  const showList = users.length > 1
  const wide = useWide()
  const [selRef, ask] = useRevealOnLoad(detail.loading ? LOADING : (detail.data ?? detail.error ?? null), wide, !!asked)
  const pick = (name, e) => {
    if (!wide && selectedUser === name) { setSelectedUser(null); return }
    ask()
    setSelectedUser(name)
    if (!wide) reveal(e.currentTarget)
  }
  // Staff look for who could use help: by default only people whose measured
  // jobs fall short somewhere, lowest scores first (the server's order).
  const [site, setSite] = useState('')
  const [onlyNeeds, setOnlyNeeds] = useState(isStaff())
  const sites = [...new Set(users.flatMap((u) => u.sites || []))].sort()
  const shown = users.filter((u) =>
    (!site || (u.sites || []).includes(site)) && (!onlyNeeds || (u.needs_work || []).length > 0))

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const ins = detail.data
  const verdicts = (ins?.issues || []).filter((i) => i.kind === 'verdict')
  const dimensions = (ins?.issues || []).filter((i) => i.kind === 'dimension')
  // Cores, memory and GPUs first; the time limit and I/O, which count less in
  // the overall score, after them and shorter (fix 114).
  const main = dimensions.filter((d) => !countsLess(d))
  const less = dimensions.filter(countsLess)
  const viewer = { me, mine: !!ins && ins.user === me }
  const body = (
    !selectedUser ? (
            <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">
              Select a user to view recommendations
            </div>
          ) : detail.loading ? (
            <div className="flex items-center gap-2 text-muted-foreground p-8 justify-center"><Loader2 className="h-4 w-4 animate-spin" /></div>
          ) : detail.error || ins?.error ? (
            <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">{ins?.error || detail.error}</div>
          ) : ins ? (
            <>
              {/* Summary header */}
              <div className="rounded-lg border border-border bg-card p-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-lg font-medium">{ins.user}</h2>
                    <div className="text-xs text-muted-foreground mt-0.5">
                      {ins.total_job_count} jobs ({ins.window_days}d) · {ins.session_count} workstation sessions ({ins.session_window_days}d)
                    </div>
                  </div>
                  {ins.overall_score > 0 && (
                    <div className="text-right">
                      <div className="flex items-center justify-end gap-1 text-xs text-muted-foreground">
                        Overall
                        <InfoTip label="What the overall score means">{overallHelp(ins.window_days ?? 90, ins.weights)}</InfoTip>
                      </div>
                      <div className="text-lg font-semibold text-brand-400">{ins.overall_score.toFixed(1)}</div>
                    </div>
                  )}
                </div>
              </div>

              {/* Verdicts lead */}
              {verdicts.map((v, i) => <VerdictCard key={`v-${i}`} issue={v} />)}

              {/* Dimension issues: cores, memory and GPUs; then those that count less */}
              {main.length > 0 && (
                <div className="space-y-3">
                  <h3 className="flex items-center gap-1 text-xs font-medium text-muted-foreground uppercase tracking-wide pt-1">
                    Job Efficiency
                    <InfoTip label="How these are chosen">{ISSUES_HELP}</InfoTip>
                  </h3>
                  {(() => {
                    const seen = new Set()
                    return main.map((d, i) => {
                      const firstOfDim = !seen.has(d.dimension_key)
                      seen.add(d.dimension_key)
                      return <DimensionCard key={`d-${i}`} issue={d} showFraming={firstOfDim} viewer={viewer} />
                    })
                  })()}
                </div>
              )}
              {less.length > 0 && (
                <div className="space-y-2">
                  <CountsLessHeading weights={ins.weights} />
                  {less.map((d, i) => <DimensionCard key={`l-${i}`} issue={d} compact viewer={viewer} />)}
                </div>
              )}

              {/* Nothing to report */}
              {verdicts.length === 0 && dimensions.length === 0 && (
                <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">
                  {(ins.total_job_count || 0) === 0 && (ins.session_count || 0) === 0
                    ? 'Not enough history yet to make recommendations.'
                    : `No recommendations: ${ins.user === me ? 'your' : "this user's"} resource use looks healthy.`}
                </div>
              )}
            </>
          ) : null
  )

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Lightbulb className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{isStaff() ? 'Recommendations' : 'What would help'}</h1>
      </div>

      {users.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm text-muted-foreground">
            {data?.scoped
              ? 'Recommendations appear once some of your jobs or workstation sessions have been analysed.'
              : 'No one has analysed jobs or sessions yet.'}
          </p>
        </div>
      ) : (
      <div className="grid lg:grid-cols-4 gap-4">
        {/* User list */}
        {showList && (
        <div className="rounded-lg border border-border bg-card overflow-hidden">
          <div className="px-4 py-3 border-b border-border bg-muted/50 space-y-2">
            <h3 className="text-xs font-medium text-muted-foreground flex items-center gap-2">
              <Users className="h-3.5 w-3.5" /> People
              <span className="tabular-nums">{shown.length} of {users.length}</span>
              <InfoTip label="How this list is chosen">
                Everyone who ran a job or logged in on a monitored workstation. The score is
                the person's average over the measured jobs that finished in the last 90 days
                (CPU, memory, GPU, I/O and the time limit each scored 0–100, then averaged
                {weightsOrNull(data?.weights) ? `, counting each by its weight: ${weightWords(data.weights)}` : ''}), the same
                score as on People over time and in Groups' reports. Lowest first. "Work on" names the measures
                averaging below 65, worst first. People with no measured jobs have no score.
              </InfoTip>
            </h3>
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              {sites.length > 1 && (
                <select value={site} onChange={(e) => setSite(e.target.value)}
                        aria-label="Site"
                        className="rounded border border-border bg-background px-1.5 py-0.5">
                  <option value="">All sites</option>
                  {sites.map((x) => <option key={x} value={x}>{x}</option>)}
                </select>
              )}
              <label className="flex items-center gap-1 text-muted-foreground">
                <input type="checkbox" checked={onlyNeeds} onChange={(e) => setOnlyNeeds(e.target.checked)} />
                Only with something to work on
              </label>
            </div>
          </div>
          <div className="divide-y divide-border lg:max-h-[600px] lg:overflow-y-auto">
            {shown.length === 0 && (
              <p className="px-4 py-6 text-center text-xs text-muted-foreground">No one matches.</p>
            )}
            {shown.map((u) => (
              <Fragment key={u.user_name}>
              <button
                ref={selectedUser === u.user_name ? selRef : undefined}
                onClick={(e) => pick(u.user_name, e)}
                aria-expanded={wide ? undefined : selectedUser === u.user_name}
                className={cn(
                  'w-full text-left px-4 py-3 transition-colors scroll-mt-2',
                  selectedUser === u.user_name ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium">{u.user_name}</span>
                  {u.avg_score != null && (
                    <span className={cn('text-xs font-medium tabular-nums',
                      u.avg_score < 50 ? 'text-red-400' : u.avg_score < 65 ? 'text-amber-400' : 'text-brand-400')}>
                      {u.avg_score?.toFixed(1)}
                    </span>
                  )}
                </div>
                <div className="text-[10px] text-muted-foreground mt-0.5">
                  {u.job_count} jobs (90 days)
                  {(u.needs_work || []).length > 0 &&
                    <> · work on {u.needs_work.map((d) => DIM_NAMES[d] || d).join(', ')}</>}
                </div>
              </button>
              {!wide && selectedUser === u.user_name && <InlineDetail>{body}</InlineDetail>}
              </Fragment>
            ))}
          </div>
        </div>
        )}

        {/* Detail */}
        {(wide || !showList) && (
        <div className={cn(showList ? 'lg:col-span-3' : 'lg:col-span-4', 'space-y-4')}>
          {body}
        </div>
        )}
      </div>
      )}
    </div>
  )
}

import { useState } from 'react'
import { cn } from '@/lib/utils'
import { Link } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { UserCircle, Loader2, AlertTriangle } from 'lucide-react'
import { IssueList } from '@/components/InsightCards'
import { countsLess, weightWords, weightsOrNull } from '@/lib/flaggedJobs'
import { InteractiveCard } from '@/components/InteractiveCard'
import {
  Score, ScoreBar, Change, changeWords, DIM_NAMES, DIM_ORDER, MAIN_DIMS, plural,
} from '@/components/Scores'
import { WeekChart } from '@/components/WeekChart'
import { currentUser } from '@/lib/session'
import { InfoTip } from '@/components/common/InfoTip'
import { LoginNodeCard } from '@/components/LoginNodeCard'
import { EmailChoice } from '@/components/EmailChoice'
import { ADVICE_NOTE, DIM_HELP, ISSUES_HELP, measuredHelp, overallHelp, sessionsHelp } from '@/lib/help'

// Your own jobs, scored the way Trajectory and Group Reports score everyone:
// only jobs NØMAÐ measured, the overall your dimension averages weighed by [edu.weights],
// and the trend the change between your first and last week with measured
// jobs. Every figure says how many jobs it rests on.

// nomad 1.7.6 gives the change as a number; 1.7.5 gave only a word.
function Trend({ ins }) {
  if (!('overall_change' in ins)) {
    return <span>{{ improving: 'Improving', declining: 'Declining', stable: 'Steady' }[ins.overall_trajectory] || ''}</span>
  }
  if (ins.overall_change == null) return <span>{changeWords(null)}</span>
  return <><Change value={ins.overall_change} /><span>since your first measured week</span></>
}

function Card({ label, help, children }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <p className="flex items-center gap-1 text-xs uppercase tracking-wide text-muted-foreground">
        {label}
        {help && <InfoTip label={`What "${label}" means`}>{help}</InfoTip>}
      </p>
      {children}
    </div>
  )
}

// The dimensions that count fully lead (fix 114): cores, memory, GPUs. The time
// limit and I/O, which count less in the overall score, follow in a line.

export function MyActivityPage() {
  const { data, loading, error } = useApi('/edu/me')
  // Each score's change and the weeks (fix 121: Over time's, on this page).
  const me = currentUser()?.username
  const { data: over } = useApi(me ? `/edu/trajectory?user_name=${encodeURIComponent(me)}` : null)
  const traj = over?.trajectory
  // A score's "see the jobs" opens that dimension's card below (fix 114).
  const [openKey, setOpenKey] = useState(null)

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-muted-foreground">
        <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading...
      </div>
    )
  }
  if (error) {
    return (
      <div className="flex h-64 flex-col items-center justify-center gap-1 text-center">
        <p className="flex items-center text-destructive">
          <AlertTriangle className="mr-2 h-5 w-5" /> Your activity could not be loaded ({error}).
        </p>
        <p className="text-sm text-muted-foreground">
          Try again in a minute. If it keeps happening, tell support under Report Issue.
        </p>
      </div>
    )
  }

  const ins = data?.insights
  const inter = data?.interactive
  const issues = ins?.issues || []
  // nomad 1.7.6 scores measured jobs only and says how many finished; 1.7.5
  // scored every finished job, so there the count is "analysed", not "measured".
  const measuredOnly = ins != null && 'finished_job_count' in ins
  const scored = ins?.job_count ?? 0
  const finished = ins?.finished_job_count ?? scored          // finished in the window
  const ran = ins?.total_job_count ?? finished                // any state
  const sessions = ins?.session_count ?? 0
  const days = ins?.window_days ?? 90
  const hasHistory = ran > 0 || scored > 0 || sessions > 0
  const dims = ins?.dimensions || {}
  const scoredDims = DIM_ORDER.filter((d) => dims[d] != null)
  const unscoredDims = DIM_ORDER.filter((d) => dims[d] == null)
  const mainDims = scoredDims.filter((d) => MAIN_DIMS.includes(d)).sort((a, b) => MAIN_DIMS.indexOf(a) - MAIN_DIMS.indexOf(b))
  const lessDims = scoredDims.filter((d) => !MAIN_DIMS.includes(d))
  const flaggedIn = (d) => issues.filter((i) => i.dimension_key === d && (i.jobs || []).length)
    .reduce((n, i) => n + (Number(i.affected_jobs) || i.jobs.length), 0)
  const seeJobs = (d) => {
    const n = flaggedIn(d)
    return n ? (
      <button type="button" onClick={() => setOpenKey({ key: d, n: Date.now() })}
              className="text-brand-400 hover:underline">
        see the {n === 1 ? 'job' : `${n} jobs`}
      </button>
    ) : null
  }
  const lessIssues = issues.filter(countsLess)
  const mainIssues = issues.filter((i) => !countsLess(i))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <UserCircle className="h-6 w-6 text-brand-500" aria-hidden="true" />
        <h1 className="text-2xl font-semibold tracking-tight">How I'm doing</h1>
        <span className="font-mono text-sm text-muted-foreground">{data?.user}</span>
        {/* One page since fix 121: what Over time and What would help showed is here. */}
      </div>

      {/* Heavy use of a login node, with the better way (fix 95): whatever else the page has. */}
      <LoginNodeCard data={data?.login_node} />

      {!hasHistory && inter ? (
        // Only RStudio and Jupyter so far: that card, and a word on batch jobs.
        <>
          <InteractiveCard data={inter} />
          <p className="text-sm text-muted-foreground">
            No batch jobs yet. Once you run some on the clusters, this page also shows how
            efficiently they used what they asked for, and what to change.
          </p>
        </>
      ) : !hasHistory ? (
        // Most people opening this for the first time have no history. That is
        // not an error, and it should not look like one.
        <div className="rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-muted-foreground">
            {data?.message || 'No job history found for this account yet.'}
          </p>
          <p className="mt-2 text-sm text-muted-foreground">
            Once you have run some jobs, this page shows how efficiently they
            used the resources they asked for, and what to change.
          </p>
        </div>
      ) : (
        <>
          {/* Workstation sessions only for someone who has them (fix 114: fewer figures for most people). */}
          <div className={cn('grid gap-4', sessions > 0 ? 'sm:grid-cols-3' : 'sm:grid-cols-2')}>
            <Card label="Overall score" help={overallHelp(days, ins?.weights)}>
              <p className="mt-1 text-2xl">
                {scored > 0 && ins.overall_score != null ? <Score value={ins.overall_score} /> : '—'}
              </p>
              <div className="mt-1 flex items-center gap-2 text-sm text-muted-foreground">
                {scored > 0 ? (
                  <Trend ins={ins} />
                ) : (
                  <span>no measured jobs to score</span>
                )}
              </div>
            </Card>
            <Card label={measuredOnly ? 'Jobs measured' : 'Jobs analysed'} help={measuredHelp(days)}>
              <p className="mt-1 text-2xl font-semibold">{scored.toLocaleString()}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {measuredOnly
                  ? `of ${plural(finished, 'finished job')}, last ${days} days${ran > finished ? ` · ${ran.toLocaleString()} in all` : ''}`
                  : `of ${ran.toLocaleString()} run, last ${days} days`}
              </p>
            </Card>
            {sessions > 0 && (
              <Card label="Workstation sessions" help={sessionsHelp(ins.session_window_days ?? 7)}>
                <p className="mt-1 text-2xl font-semibold">{sessions}</p>
                <p className="mt-1 text-sm text-muted-foreground">last {ins.session_window_days ?? 7} days</p>
              </Card>
            )}
          </div>

          <InteractiveCard data={inter} />

          {scoredDims.length > 0 && (
            <div className="rounded-lg border border-border bg-card p-4 space-y-3">
              <h2 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Your scores by dimension · average over {plural(scored, 'measured job')}
              </h2>
              <div className="grid gap-x-8 gap-y-3 md:grid-cols-2">
                {mainDims.map((d) => <ScoreBar key={d} label={DIM_NAMES[d]} value={dims[d]} help={DIM_HELP[d]}
                                               note={seeJobs(d)} change={over ? traj?.improvement?.[d] ?? null : undefined} />)}
              </div>
              {lessDims.length > 0 && (
                <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                  <span className="inline-flex items-center gap-1">
                    Counting less
                    <InfoTip label="Why these count less">
                      {weightsOrNull(ins?.weights)
                        ? `In the overall score: ${weightWords(ins.weights)}. The cores and memory a job holds keep others waiting; a generous time limit mostly makes the job itself start later.`
                        : 'The cores and memory a job holds keep others waiting; a generous time limit mostly makes the job itself start later.'}
                    </InfoTip>
                  </span>
                  {lessDims.map((d) => (
                    <span key={d} className="inline-flex items-center gap-1">
                      {DIM_NAMES[d]} <Score value={dims[d]} />
                      {over && <Change value={traj?.improvement?.[d] ?? null} />}
                      <InfoTip label={`What ${DIM_NAMES[d]} measures`}>{DIM_HELP[d]}</InfoTip>
                      {seeJobs(d) && <span className="text-[11px]">· {seeJobs(d)}</span>}
                    </span>
                  ))}
                </p>
              )}
              {unscoredDims.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Not scored: {unscoredDims.map((d) => DIM_NAMES[d]).join(', ')} — not measured for
                  these jobs, or not used by them.
                </p>
              )}
            </div>
          )}

          {scored === 0 && issues.length === 0 ? (
            <div className="rounded-lg border border-border bg-card p-6 text-center">
              <p className="text-sm text-muted-foreground">
                {finished > 0
                  ? `You finished ${plural(finished, 'job')} in the last ${days} days, but NØMAÐ measured none of them, so there is nothing to score yet.`
                  : 'Only interactive sessions so far. Batch jobs you submit will be analysed here once they finish.'}
              </p>
            </div>
          ) : mainIssues.length === 0 && lessIssues.length === 0 ? (
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-6 text-center">
              <p className="text-emerald-400">Nothing needs attention.</p>
              <p className="mt-1 text-sm text-muted-foreground">
                In your {plural(scored, measuredOnly ? 'measured job' : 'job')}, no dimension falls short in most of them.
              </p>
            </div>
          ) : (
            <>
              {mainIssues.length > 0 && (
                <div className="space-y-3">
                  <h2 className="flex items-center gap-1 text-sm font-medium uppercase tracking-wide text-muted-foreground">
                    What to change
                    <InfoTip label="How these are chosen">{ISSUES_HELP}</InfoTip>
                  </h2>
                  <IssueList issues={issues} only="main" weights={ins?.weights} openKey={openKey}
                             viewer={{ me: data?.user, mine: true }} />
                </div>
              )}
              {/* The time limit and I/O apart from what to change (fix 114): they count less. */}
              {lessIssues.length > 0 && (
                <div className="space-y-2">
                  <h2 className="flex items-center gap-1 text-sm font-medium uppercase tracking-wide text-muted-foreground">
                    Also worth a look
                    <InfoTip label="Why these are apart">
                      These count less in your overall score: the cores and memory a job holds keep others
                      waiting, while a generous time limit mostly makes the job itself start later.
                    </InfoTip>
                  </h2>
                  <IssueList issues={issues} only="less" weights={ins?.weights} openKey={openKey}
                             viewer={{ me: data?.user, mine: true }} />
                </div>
              )}
              <p className="text-[11px] text-muted-foreground">{ADVICE_NOTE}</p>
            </>
          )}
        </>
      )}

      {/* Week by week, once there are enough weeks to read a direction in (fix 121). */}
      {hasHistory && <WeekChart traj={traj} dims={[...mainDims, ...lessDims]} days={over?.days ?? 90} />}

      {/* The weekly email about this page's news, on or off (fix 96). */}
      <EmailChoice />

      {/* Your space on the storage servers (fix 49) is under Me > My storage (fix 54). */}
      <p className="text-sm text-muted-foreground">
        Your space on the storage servers is under <Link to="/storage" className="text-brand-400 hover:underline">My storage</Link>;
        your running and waiting jobs are on <Link to="/home" className="text-brand-400 hover:underline">Home</Link>.
      </p>
    </div>
  )
}

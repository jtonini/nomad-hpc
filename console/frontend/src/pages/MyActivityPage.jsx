import { useState } from 'react'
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
          {/* One card to start from (the page rules): the score, what it rests
              on, its direction, and what follows in a sentence. Workstation
              sessions only for someone who has them (fix 114). */}
          <section aria-label="Your score" className="flex flex-wrap items-center gap-x-8 gap-y-3 rounded-lg border border-border bg-card p-5">
            <div>
              <p className="flex items-center gap-1 text-sm text-muted-foreground">
                Overall score <InfoTip label='What "Overall score" means'>{overallHelp(days, ins?.weights)}</InfoTip>
              </p>
              <p className="text-4xl leading-tight">
                {scored > 0 && ins.overall_score != null ? <Score value={ins.overall_score} /> : '—'}
              </p>
            </div>
            <div className="min-w-0 flex-1 basis-72 space-y-1 text-sm">
              <p>
                {scored > 0 ? (
                  measuredOnly
                    ? `Over your ${plural(scored, 'measured job')} of the last ${days} days${ran > scored ? ` (${ran.toLocaleString()} in all)` : ''}.`
                    : `Over ${plural(scored, 'analysed job')} of the ${ran.toLocaleString()} you ran in the last ${days} days.`
                ) : `No measured jobs to score in the last ${days} days.`}
                {' '}<InfoTip label={measuredOnly ? 'What "measured" means' : 'What "analysed" means'} className="align-middle">{measuredHelp(days)}</InfoTip>
              </p>
              {scored > 0 && <p className="flex items-center gap-2 text-muted-foreground"><Trend ins={ins} /></p>}
              {sessions > 0 && (
                <p className="text-muted-foreground">
                  {plural(sessions, 'workstation session')} in the last {ins.session_window_days ?? 7} days.{' '}
                  <InfoTip label='What "Workstation sessions" means' className="align-middle">{sessionsHelp(ins.session_window_days ?? 7)}</InfoTip>
                </p>
              )}
              {scored > 0 && (
                mainIssues.length > 0 ? (
                  <p className="font-medium">
                    {mainIssues.length === 1 ? 'One change would help most' : `${mainIssues.length} changes would help most`}: below.
                  </p>
                ) : lessIssues.length > 0 ? (
                  <p className="font-medium">Nothing that counts fully needs attention; {lessIssues.length === 1 ? 'one thing is' : `${lessIssues.length} things are`} worth a look below.</p>
                ) : (
                  <p className="font-medium text-emerald-600 dark:text-emerald-400">
                    Nothing needs attention: in most of your jobs, no dimension falls short.
                  </p>
                )
              )}
            </div>
          </section>

          <InteractiveCard data={inter} />

          {scored === 0 && issues.length === 0 ? (
            <div className="rounded-lg border border-border bg-card p-6 text-center">
              <p className="text-sm text-muted-foreground">
                {finished > 0
                  ? `You finished ${plural(finished, 'job')} in the last ${days} days, but NØMAÐ measured none of them, so there is nothing to score yet.`
                  : 'Only interactive sessions so far. Batch jobs you submit will be analysed here once they finish.'}
              </p>
            </div>
          ) : (
            <>
              {mainIssues.length > 0 && (
                <section aria-labelledby="change" className="space-y-3">
                  <h2 id="change" className="flex items-center gap-1 text-lg font-semibold">
                    What to change
                    <InfoTip label="How these are chosen">{ISSUES_HELP}</InfoTip>
                  </h2>
                  <IssueList issues={issues} only="main" weights={ins?.weights} openKey={openKey} numbered
                             viewer={{ me: data?.user, mine: true }} />
                </section>
              )}
              {/* The time limit and I/O apart from what to change (fix 114): they count less. */}
              {lessIssues.length > 0 && (
                <section aria-labelledby="less" className="space-y-3">
                  <h2 id="less" className="flex items-center gap-1 text-base font-semibold">
                    Also worth a look
                    <InfoTip label="Why these are apart">
                      These count less in your overall score: the cores and memory a job holds keep others
                      waiting, while a generous time limit mostly makes the job itself start later.
                    </InfoTip>
                  </h2>
                  <IssueList issues={issues} only="less" weights={ins?.weights} openKey={openKey}
                             viewer={{ me: data?.user, mine: true }} />
                </section>
              )}
            </>
          )}

          {/* Each dimension's score, after what to change (the page rules: the summary
              and what to do first, the figures behind them next). */}
          {scoredDims.length > 0 && (
            <section aria-labelledby="scores" className="space-y-3">
              <h2 id="scores" className="text-lg font-semibold">
                Your scores <span className="text-sm font-normal text-muted-foreground">· the average over {plural(scored, 'measured job')}</span>
              </h2>
              <div className="space-y-3 rounded-lg border border-border bg-card p-4">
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
                        {seeJobs(d) && <span>· {seeJobs(d)}</span>}
                      </span>
                    ))}
                  </p>
                )}
                {unscoredDims.length > 0 && (
                  <p className="text-xs text-muted-foreground">
                    Not scored: {unscoredDims.map((d) => DIM_NAMES[d]).join(', ')} (not measured for
                    these jobs, or not used by them).
                  </p>
                )}
              </div>
            </section>
          )}
        </>
      )}

      {/* Week by week, once there are enough weeks to read a direction in (fix 121). */}
      {hasHistory && <WeekChart traj={traj} dims={[...mainDims, ...lessDims]} days={over?.days ?? 90} />}

      {/* The weekly email about this page's news, on or off (fix 96). */}
      <EmailChoice />

      {/* Your space on the storage servers (fix 49) is under Me > My storage (fix 54);
          what nomad keeps of the advice it showed, when it showed some, at the end. */}
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>
          Your space on the storage servers is under <Link to="/storage" className="text-brand-400 hover:underline">My storage</Link>;
          your running and waiting jobs are on <Link to="/home" className="text-brand-400 hover:underline">Home</Link>.
        </p>
        {issues.length > 0 && <p>{ADVICE_NOTE}</p>}
      </div>
    </div>
  )
}

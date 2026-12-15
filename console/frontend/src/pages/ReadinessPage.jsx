import { useApi } from '@/hooks/useApi'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  Activity, CheckCircle2, XCircle, Database, Loader2, AlertTriangle,
  TrendingUp, BarChart3, Clock, Lightbulb,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { pctOf } from '@/lib/trainModel'
import { TrainModel } from '@/components/TrainModel'

// One score: its bar the brand colour, amber only when it is low (the page
// rules: colour where something needs doing).
function ScoreBar({ label, score, detail }) {
  const low = score < 50
  const level = score >= 90 ? 'Excellent' : score >= 70 ? 'Good' : score >= 50 ? 'Fair' : 'Low'
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <span className="text-sm">{label}</span>
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{score}%</span>
          <span className={cn('text-xs', low ? 'text-amber-400' : 'text-muted-foreground')}>{level}</span>
        </div>
      </div>
      <ProgressBar value={score} color={low ? 'bg-amber-500' : 'bg-brand-500'} />
      {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
    </div>
  )
}

const sentence = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1).toLowerCase() : '')

export function ReadinessPage() {
  const { data, loading, error } = useApi('/readiness/summary')

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin mr-2" />
        Running readiness assessment...
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex items-center justify-center h-64 text-destructive">
        <AlertTriangle className="h-5 w-5 mr-2" />
        Failed to assess readiness: {error}
      </div>
    )
  }

  if (!data) return null

  const failureRate = data.total_jobs > 0
    ? ((data.failure_jobs / data.total_jobs) * 100).toFixed(1)
    : 0
  const successRate = data.total_jobs > 0
    ? ((data.success_jobs / data.total_jobs) * 100).toFixed(0)
    : 0

  // nomad gives the estimate as a share (0.95): shown as a percent (fix 110; was "0.95%")
  const accuracy = pctOf(data.estimated_accuracy)
  const ci = (data.confidence_interval || []).map(pctOf)

  const te = data.time_estimate
  const rate = Boolean(te && (te.jobs_per_day != null || te.failures_per_day != null))
  const statusColor = data.overall_score >= 50 ? 'text-muted-foreground' : 'text-amber-400'

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Activity className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Data readiness</h1>
      </div>

      {/* The one summary: the overall score, and the four it is made of */}
      <div className="rounded-lg border border-border bg-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-4">
            <Database className="h-8 w-8 text-brand-500" />
            <div>
              <div className="text-sm text-muted-foreground">Overall</div>
              <div className="flex items-baseline gap-3">
                <span className="text-3xl font-bold">{data.overall_score}%</span>
                <span className={cn('text-base font-medium', statusColor)}>
                  {sentence(data.status)}
                </span>
              </div>
            </div>
          </div>
          {data.ready_for_training ? (
            <div className="flex items-center gap-2 text-sm font-medium">
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
              Ready for ML training
            </div>
          ) : (
            <div className="flex items-center gap-2 text-sm font-medium">
              <Clock className="h-4 w-4 text-muted-foreground" />
              Still collecting data
            </div>
          )}
        </div>
        <div className="space-y-4 border-t border-border pt-4">
          <ScoreBar label="Number of jobs" score={data.sample_score} />
          <ScoreBar
            label="Balance of finished and failed"
            score={data.balance_score}
            detail={`failure rate: ${failureRate}% (best between 15 and 35%)`}
          />
          <ScoreBar label="Quality of the readings" score={data.feature_score} />
          <ScoreBar label="How recent" score={data.recency_score} />
        </div>
      </div>

      {/* How many jobs, against the three thresholds */}
      <div className="rounded-lg border border-border bg-card p-6 space-y-4">
        <h2 className="text-base font-semibold flex items-center gap-2">
          <BarChart3 className="h-4 w-4 text-muted-foreground" />
          How many jobs
        </h2>
        <p className="text-sm">
          <span className="font-semibold">{data.total_jobs.toLocaleString()}</span> jobs:{' '}
          {successRate}% finished well, {failureRate}% failed.{' '}
          <span className="text-muted-foreground">
            At least {data.minimum_jobs.toLocaleString()} are needed, {data.recommended_jobs.toLocaleString()} suggested,
            {' '}{data.optimal_jobs.toLocaleString()} best.
          </span>
        </p>
        {/* Threshold bar */}
        <div className="relative h-3 rounded-full bg-muted overflow-hidden">
          <div
            className="absolute inset-y-0 left-0 bg-brand-500 rounded-full transition-all"
            style={{ width: `${Math.min(100, (data.total_jobs / data.optimal_jobs) * 100)}%` }}
          />
          {/* Markers */}
          <div className="absolute inset-y-0 border-l border-dashed border-foreground/60" style={{ left: `${(data.minimum_jobs / data.optimal_jobs) * 100}%` }} />
          <div className="absolute inset-y-0 border-l border-dashed border-foreground/60" style={{ left: `${(data.recommended_jobs / data.optimal_jobs) * 100}%` }} />
        </div>
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>0</span>
          <span>at least ({data.minimum_jobs.toLocaleString()})</span>
          <span>suggested ({data.recommended_jobs.toLocaleString()})</span>
          <span>best ({data.optimal_jobs.toLocaleString()})</span>
        </div>
      </div>

      {/* Training the model (fix 110): measured, so before the estimate (fix 112) */}
      <TrainModel />

      {/* Model Performance Estimate; beside it the rate, only when there is one */}
      <div className={cn('grid gap-4', rate && 'md:grid-cols-2')}>
        <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-muted-foreground" />
            Estimated from the amount of data
          </h2>
          <div>
            <div className="text-3xl font-bold">{accuracy}%</div>
            <div className="text-xs text-muted-foreground">
              A guess at the accuracy a model could reach with this much data: no model was trained for it.
              The model, above, says how a trained one did.
            </div>
          </div>
          {ci.length === 2 && ci[0] !== ci[1] && (
            <div className="text-sm text-muted-foreground">
              95% CI: {ci[0]}% – {ci[1]}%
            </div>
          )}
          <ProgressBar value={accuracy} color="bg-brand-500" />
        </div>

        {/* How fast jobs come in (ready or not is said once, at the top) */}
        {rate && <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Clock className="h-4 w-4 text-muted-foreground" />
            How fast jobs come in
          </h2>
          {data.time_estimate && (
            <>
              <div className="space-y-2 text-sm">
                {data.time_estimate.jobs_per_day != null && (
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Jobs now</span>
                    <span className="font-medium">{data.time_estimate.jobs_per_day?.toFixed(1)} jobs/day</span>
                  </div>
                )}
                {data.time_estimate.failures_per_day != null && (
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Failed jobs now</span>
                    <span className="font-medium">{data.time_estimate.failures_per_day?.toFixed(2)} failures/day</span>
                  </div>
                )}
              </div>
            </>
          )}
        </div>}
      </div>

      {/* Recommendations */}
      {data.recommendations && data.recommendations.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Lightbulb className="h-4 w-4 text-muted-foreground" />
            What to do next
          </h2>
          <div className="space-y-2">
            {data.recommendations.map((rec, i) => (
              <div key={i} className="flex items-start gap-3 text-sm">
                {/* nomad tags each line: [ok] done, [!] a problem, [*] or [..] a hint */}
                {rec.startsWith('[ok]') ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                ) : rec.startsWith('[!]') ? (
                  <AlertTriangle className="h-4 w-4 text-amber-500 shrink-0 mt-0.5" />
                ) : (
                  <Lightbulb className="h-4 w-4 text-muted-foreground shrink-0 mt-0.5" />
                )}
                <span className="text-muted-foreground">{rec.replace(/^\[[^\]]*\]\s*/, '')}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

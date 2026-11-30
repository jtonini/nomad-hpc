import { useApi } from '@/hooks/useApi'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  Activity, CheckCircle2, XCircle, Database, Loader2, AlertTriangle,
  TrendingUp, Target, BarChart3, Clock, Lightbulb,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { pctOf } from '@/lib/trainModel'
import { TrainModel } from '@/components/TrainModel'

function ScoreBar({ label, score, detail }) {
  const color = score >= 90 ? 'bg-emerald-500' : score >= 70 ? 'bg-brand-500' : score >= 50 ? 'bg-amber-500' : 'bg-red-500'
  const level = score >= 90 ? 'Excellent' : score >= 70 ? 'Good' : score >= 50 ? 'Fair' : 'Low'
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <span className="text-sm">{label}</span>
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{score}%</span>
          <span className={cn('text-xs px-1.5 py-0.5 rounded',
            score >= 90 ? 'text-emerald-400' : score >= 70 ? 'text-brand-400' : score >= 50 ? 'text-amber-400' : 'text-red-400'
          )}>{level}</span>
        </div>
      </div>
      <ProgressBar value={score} color={color} />
      {detail && <p className="text-[11px] text-muted-foreground">{detail}</p>}
    </div>
  )
}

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

  const statusColor = data.overall_score >= 90 ? 'text-emerald-400' :
    data.overall_score >= 70 ? 'text-brand-400' : data.overall_score >= 50 ? 'text-amber-400' : 'text-red-400'

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Activity className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Data readiness</h1>
      </div>

      {/* Overall Status */}
      <div className="rounded-lg border border-border bg-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-4">
            <Database className="h-8 w-8 text-brand-500" />
            <div>
              <div className="text-sm text-muted-foreground">Status</div>
              <div className="flex items-center gap-3">
                <span className="text-3xl font-bold">{data.overall_score}%</span>
                <span className={cn('text-lg font-medium uppercase', statusColor)}>
                  {data.status}
                </span>
              </div>
            </div>
          </div>
          {data.ready_for_training ? (
            <div className="flex items-center gap-2 rounded-md bg-emerald-500/10 border border-emerald-500/30 px-3 py-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
              <span className="text-sm text-emerald-400 font-medium">Ready for ML training</span>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-md bg-amber-500/10 border border-amber-500/30 px-3 py-2">
              <Clock className="h-4 w-4 text-amber-500" />
              <span className="text-sm text-amber-400 font-medium">Collecting data...</span>
            </div>
          )}
        </div>
        <ProgressBar
          value={data.overall_score}
          label="Overall Readiness"
          color={data.overall_score >= 90 ? 'bg-emerald-500' : data.overall_score >= 70 ? 'bg-brand-500' : 'bg-amber-500'}
        />
      </div>

      {/* Sample Size */}
      <div className="rounded-lg border border-border bg-card p-6 space-y-4">
        <h3 className="text-sm font-medium flex items-center gap-2">
          <BarChart3 className="h-4 w-4 text-muted-foreground" />
          Sample Size
        </h3>
        <div className="grid grid-cols-3 gap-4">
          <div className="text-center">
            <div className="text-2xl font-bold">{data.total_jobs.toLocaleString()}</div>
            <div className="text-xs text-muted-foreground">Total Jobs</div>
          </div>
          <div className="text-center">
            <div className="text-2xl font-bold">{successRate}%/{failureRate}%</div>
            <div className="text-xs text-muted-foreground">Success/Fail</div>
          </div>
          <div className="text-center">
            <div className="text-sm text-muted-foreground">Thresholds</div>
            <div className="text-xs mt-1">
              min:{data.minimum_jobs} | rec:{data.recommended_jobs} | opt:{data.optimal_jobs}
            </div>
          </div>
        </div>
        {/* Threshold bar */}
        <div className="relative h-3 rounded-full bg-muted overflow-hidden">
          <div
            className="absolute inset-y-0 left-0 bg-brand-500 rounded-full transition-all"
            style={{ width: `${Math.min(100, (data.total_jobs / data.optimal_jobs) * 100)}%` }}
          />
          {/* Markers */}
          <div className="absolute inset-y-0 border-l border-dashed border-amber-500" style={{ left: `${(data.minimum_jobs / data.optimal_jobs) * 100}%` }} />
          <div className="absolute inset-y-0 border-l border-dashed border-brand-400" style={{ left: `${(data.recommended_jobs / data.optimal_jobs) * 100}%` }} />
        </div>
        <div className="flex justify-between text-[10px] text-muted-foreground">
          <span>0</span>
          <span className="text-amber-400">min ({data.minimum_jobs})</span>
          <span className="text-brand-400">rec ({data.recommended_jobs})</span>
          <span>opt ({data.optimal_jobs})</span>
        </div>
      </div>

      {/* Readiness Scores */}
      <div className="rounded-lg border border-border bg-card p-6 space-y-4">
        <h3 className="text-sm font-medium flex items-center gap-2">
          <Target className="h-4 w-4 text-muted-foreground" />
          Readiness Scores
        </h3>
        <ScoreBar label="Sample Size" score={data.sample_score} />
        <ScoreBar
          label="Class Balance"
          score={data.balance_score}
          detail={`failure rate: ${failureRate}% (ideal: 15-35%)`}
        />
        <ScoreBar label="Feature Quality" score={data.feature_score} />
        <ScoreBar label="Data Recency" score={data.recency_score} />
        <div className="border-t border-border pt-3">
          <ScoreBar label="Overall" score={data.overall_score} />
        </div>
      </div>

      {/* Training the model (fix 110): measured, so before the estimate (fix 112) */}
      <TrainModel />

      {/* Model Performance Estimate */}
      <div className="grid md:grid-cols-2 gap-4">
        <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h3 className="text-sm font-medium flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-muted-foreground" />
            Estimated from the amount of data
          </h3>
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
          <ProgressBar
            value={accuracy}
            color={accuracy >= 85 ? 'bg-emerald-500' : 'bg-amber-500'}
          />
        </div>

        {/* Collection Forecast */}
        <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h3 className="text-sm font-medium flex items-center gap-2">
            <Clock className="h-4 w-4 text-muted-foreground" />
            Collection Forecast
          </h3>
          {data.time_estimate && (
            <>
              <div className="space-y-2 text-sm">
                {data.time_estimate.jobs_per_day != null && (
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Current rate</span>
                    <span className="font-medium">{data.time_estimate.jobs_per_day?.toFixed(1)} jobs/day</span>
                  </div>
                )}
                {data.time_estimate.failures_per_day != null && (
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Failure rate</span>
                    <span className="font-medium">{data.time_estimate.failures_per_day?.toFixed(2)} failures/day</span>
                  </div>
                )}
              </div>
              {data.ready_for_training && (
                <div className="flex items-center gap-2 text-sm text-emerald-400 mt-2">
                  <CheckCircle2 className="h-4 w-4" />
                  Data is ready for ML training!
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Recommendations */}
      {data.recommendations && data.recommendations.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-6 space-y-3">
          <h3 className="text-sm font-medium flex items-center gap-2">
            <Lightbulb className="h-4 w-4 text-muted-foreground" />
            Recommendations
          </h3>
          <div className="space-y-2">
            {data.recommendations.map((rec, i) => (
              <div key={i} className="flex items-start gap-3 text-sm">
                {rec.startsWith('[ok]') ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0 mt-0.5" />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-amber-500 shrink-0 mt-0.5" />
                )}
                <span className="text-muted-foreground">{rec.replace('[ok] ', '').replace('[!] ', '')}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

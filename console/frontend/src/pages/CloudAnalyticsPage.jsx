import { Fragment, useState } from 'react'
import { useApi } from '@/hooks/useApi'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  BarChart3, Loader2, AlertTriangle, ChevronRight, DollarSign,
  Cpu, MemoryStick, Zap, Clock, TrendingDown, Lightbulb, ArrowRight,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { InlineDetail, usePickedRow, useWide } from '@/hooks/useWide'

const SCORE_COLOR = (s) =>
  s >= 90 ? 'bg-emerald-500' : s >= 70 ? 'bg-brand-500' : s >= 50 ? 'bg-amber-500' : 'bg-red-500'

// Colour only where something needs doing (the page rules): "Needs work"
// is amber; the rest are words.
const LEVEL_BADGE = {
  Excellent: 'text-emerald-400',
  Good: 'text-muted-foreground',
  Developing: 'text-muted-foreground',
  'Needs Work': 'bg-amber-500/15 text-amber-400',
}
const levelWords = (s) => (s ? s.charAt(0) + s.slice(1).toLowerCase() : s)

// A recommendation: a plain card, its priority on the left edge.
const PRIORITY_EDGE = {
  high: 'border-l-amber-500',
  medium: 'border-l-blue-500',
  low: 'border-l-border',
}
const words = (s) => String(s || '').replace(/-/g, ' ')
const usd = (v) => `$${Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

function InstanceDetail({ instance }) {
  if (!instance) return null

  const dims = [
    { key: 'cpu_score', label: 'CPU', level: instance.cpu_level, icon: Cpu, detail: `Avg: ${instance.avg_cpu}% · Peak: ${instance.peak_cpu}%` },
    { key: 'memory_score', label: 'Memory', level: instance.memory_level, icon: MemoryStick, detail: `Avg: ${instance.avg_memory}% · Peak: ${instance.peak_memory}%` },
    ...(instance.gpu_score != null ? [{
      key: 'gpu_score', label: 'GPU', level: instance.gpu_level, icon: Zap, detail: `Avg: ${instance.avg_gpu}% · Peak: ${instance.peak_gpu}%`
    }] : []),
    { key: 'cost_score', label: 'Cost efficiency', level: instance.cost_level, icon: DollarSign, detail: `Total: $${instance.total_cost.toFixed(2)}` },
    { key: 'idle_score', label: 'Time in use', level: null, icon: Clock, detail: `Active: ${instance.active_hours}h · Idle: ${instance.idle_hours}h` },
  ]

  return (
    <div className="space-y-4">
      {/* Header */}
      <div>
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{instance.instance_id}</span>
          <span className={cn('text-[12px] font-medium px-2 py-0.5 rounded-full', LEVEL_BADGE[instance.overall_level] || 'bg-muted text-muted-foreground')}>
            {levelWords(instance.overall_level)}
          </span>
        </div>
        <div className="text-xs text-muted-foreground mt-0.5">
          {instance.instance_type} · {instance.n_samples.toLocaleString()} samples · {instance.period_start?.split('T')[0]} → {instance.period_end?.split('T')[0]}
        </div>
      </div>

      {/* Overall Score */}
      <div className="rounded-md border border-border p-3">
        <div className="flex items-center justify-between mb-1">
          <span className="text-sm font-medium">Overall score</span>
          <span className="text-lg font-bold">{instance.overall_score}%</span>
        </div>
        <ProgressBar value={instance.overall_score} color={SCORE_COLOR(instance.overall_score)} />
      </div>

      {/* Dimension scores */}
      <div className="space-y-3">
        {dims.map(d => {
          const score = instance[d.key]
          if (score == null) return null
          const Icon = d.icon
          return (
            <div key={d.key} className="space-y-1">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Icon className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="text-sm">{d.label}</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium">{score}%</span>
                  {d.level && <span className={cn('text-xs px-1.5 py-0.5 rounded-full', LEVEL_BADGE[d.level] || '')}>{levelWords(d.level)}</span>}
                </div>
              </div>
              <ProgressBar value={score} color={SCORE_COLOR(score)} />
              <p className="text-xs text-muted-foreground">{d.detail}</p>
            </div>
          )
        })}
      </div>

      {/* Right-sizing */}
      {instance.right_size_suggestion && (
        <div className="rounded-md border border-border border-l-4 border-l-emerald-500 bg-card p-3">
          <div className="text-sm font-medium flex items-center gap-2">
            <TrendingDown className="h-4 w-4 text-emerald-400" />
            A smaller type would do
          </div>
          <div className="text-xs text-muted-foreground mt-1">
            {instance.instance_type} → <span className="text-emerald-400 font-medium">{instance.right_size_suggestion}</span>
          </div>
          <div className="text-sm font-medium mt-1">
            {instance.potential_savings_usd > 0
              ? `Save ${usd(instance.potential_savings_usd)}/week (${instance.potential_savings_pct}%)`
              : `About ${instance.potential_savings_pct}% cheaper (its cost isn't recorded here)`}
          </div>
        </div>
      )}

      {/* Recommendations */}
      {instance.recommendations && instance.recommendations.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-sm font-semibold">Recommendations</h4>
          {instance.recommendations.map((r, i) => (
            <div key={i} className="flex items-start gap-2 text-xs text-muted-foreground">
              <ArrowRight className="h-3 w-3 text-brand-400 shrink-0 mt-0.5" />
              <span>{r}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// An instance's analysis opens under its row on every screen (fix 150, as the
// Diagnostics tabs since fix 125; before, from 1024 px, in a panel beside the
// list that said "Select an instance" until one was picked). Clicking the open
// one again closes it.
export function CloudAnalyticsPage() {
  const [selectedId, setSelectedId] = useState(null)
  const wide = useWide()
  const follow = usePickedRow(wide, false)
  const pick = (id, e) => {
    if (selectedId === id) { setSelectedId(null); return }
    follow(e)
    setSelectedId(id)
  }
  const { data, loading, error } = useApi('/cloud-analytics/proficiency')
  const { data: recsData } = useApi('/cloud-analytics/recommendations')
  const { data: reportData } = useApi('/cloud-analytics/report')

  const instances = [...(data?.instances || [])].sort((a, b) => a.overall_score - b.overall_score)
  const recs = recsData?.recommendations || []
  const report = reportData?.report

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Analyzing cloud instances...</div>
  }

  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <BarChart3 className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Cloud analytics</h1>
      </div>

      {/* Summary cards */}
      {report && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="text-xs text-muted-foreground">Cost, last 7 days</div>
            <div className="text-2xl font-bold mt-1">{usd(report.total_cost_7d)}</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="text-xs text-muted-foreground">CPU use, on average</div>
            <div className="text-2xl font-bold mt-1">{report.avg_cpu_efficiency}%</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="text-xs text-muted-foreground">Waste</div>
            <div className="text-2xl font-bold mt-1">{report.waste_pct}%</div>
            <div className="text-xs text-muted-foreground">{usd(report.waste_usd)}/week could be saved</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-4">
            <div className="text-xs text-muted-foreground">Next 30 days, forecast</div>
            <div className="text-2xl font-bold mt-1">{usd(report.total_cost_30d_forecast)}</div>
          </div>
        </div>
      )}

      {/* The instances, the analysis of the picked one under its row */}
      <div className="rounded-lg border border-border bg-card overflow-hidden">
        <div className="px-4 py-3 border-b border-border bg-muted/50 text-xs font-medium text-muted-foreground">
          Instances ({instances.length}){instances.length > 0 && ', the lowest score first'}
        </div>
        {data?.not_monitored ? (
          <p className="p-4 text-sm text-muted-foreground">{data.reason}</p>
        ) : !instances.length ? (
          <p className="p-4 text-sm text-muted-foreground">No cloud instance has readings to analyse yet.</p>
        ) : (
          <div className="divide-y divide-border">
            {instances.map(inst => {
              const on = selectedId === inst.instance_id
              return (
                <Fragment key={inst.instance_id}>
                  <button
                    onClick={(e) => pick(inst.instance_id, e)}
                    aria-expanded={on}
                    className={cn(
                      'w-full text-left px-4 py-3 transition-colors scroll-mt-2',
                      on ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                    )}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <span className="text-sm font-medium break-all">{inst.instance_id}</span>
                        <div className="text-xs text-muted-foreground">{inst.instance_type}</div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-sm font-bold">{inst.overall_score}%</span>
                        <span className={cn('text-xs px-1.5 py-0.5 rounded-full', LEVEL_BADGE[inst.overall_level] || '')}>
                          {levelWords(inst.overall_level)}
                        </span>
                        <ChevronRight className={cn('h-3 w-3 text-muted-foreground transition-transform', on && 'rotate-90')} aria-hidden="true" />
                      </div>
                    </div>
                    {inst.potential_savings_usd > 0 && (
                      <div className="text-xs text-muted-foreground mt-0.5">
                        Save {usd(inst.potential_savings_usd)}/week with {inst.right_size_suggestion}
                      </div>
                    )}
                  </button>
                  {on && <InlineDetail className="max-w-5xl"><InstanceDetail instance={inst} /></InlineDetail>}
                </Fragment>
              )
            })}
          </div>
        )}
      </div>

      {/* Recommendations */}
      {recs.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-5 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Lightbulb className="h-4 w-4 text-brand-500" />
            What to change, the most first
            {recsData?.total_potential_savings_weekly > 0 && (
              <span className="ml-auto text-xs text-muted-foreground font-normal">
                {usd(recsData.total_potential_savings_weekly)}/week could be saved in all
              </span>
            )}
          </h2>
          <div className="space-y-2">
            {recs.map((r, i) => (
              <div key={i} className={cn('rounded-md border border-border border-l-4 bg-card px-4 py-3', PRIORITY_EDGE[r.priority] || PRIORITY_EDGE.low)}>
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <div className="flex items-baseline gap-2">
                    <span className="text-sm font-medium">{r.action}</span>
                    <span className="text-xs text-muted-foreground">{r.instance}{r.current_type ? `, ${r.current_type}` : ''}</span>
                  </div>
                  <span className="text-xs text-muted-foreground">{r.priority} priority · {words(r.category)}</span>
                </div>
                <div className="text-xs text-muted-foreground mt-0.5">{r.impact}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

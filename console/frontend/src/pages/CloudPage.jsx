import { useState } from 'react'
import { useApi } from '@/hooks/useApi'
import {
  Cloud,
  Server,
  Cpu,
  MemoryStick,
  Zap,
  DollarSign,
  Loader2,
  ChevronDown,
  ChevronUp,
} from 'lucide-react'
import { cn } from '@/lib/utils'

const METRIC_LABEL = {
  cpu_util: 'CPU',
  mem_util: 'Memory',
  gpu_util: 'GPU',
  gpu_mem_util: 'GPU Mem',
  net_recv_bytes: 'Net In',
  net_send_bytes: 'Net Out',
}

function metricColor(name, val) {
  if (name.includes('cpu') || name.includes('gpu') || name.includes('mem')) {
    if (val > 90) return 'text-red-500'
    if (val > 70) return 'text-yellow-500'
    return 'text-emerald-500'
  }
  return 'text-foreground'
}

function metricBg(name, val) {
  if (name.includes('cpu') || name.includes('gpu') || name.includes('mem')) {
    if (val > 90) return 'bg-red-500'
    if (val > 70) return 'bg-yellow-500'
    return 'bg-emerald-500'
  }
  return 'bg-brand-500'
}

function formatBytes(b) {
  if (b > 1e9) return (b / 1e9).toFixed(1) + ' GB'
  if (b > 1e6) return (b / 1e6).toFixed(1) + ' MB'
  return (b / 1e3).toFixed(1) + ' KB'
}

function Sparkline({ values, colorClass = 'text-emerald-500', width = 80, height = 24 }) {
  if (!values || values.length < 2) return null
  const max = Math.max(...values)
  const min = Math.min(...values)
  const range = max - min || 1
  const step = width / (values.length - 1)
  const points = values
    .map((v, i) => `${i * step},${height - ((v - min) / range) * (height - 2) - 1}`)
    .join(' ')

  return (
    <svg width={width} height={height} className="block mx-auto mt-1">
      <polyline
        points={points}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
        className={colorClass}
      />
    </svg>
  )
}

function InstanceCard({ inst, metrics, costData, sparklines }) {
  const [expanded, setExpanded] = useState(false)
  const m = metrics || {}
  const cost = costData

  return (
    <div
      className={cn(
        'rounded-lg border bg-card p-4 cursor-pointer transition-colors',
        expanded ? 'border-brand-500' : 'border-border hover:border-muted-foreground/30'
      )}
      onClick={() => setExpanded(!expanded)}
    >
      {/* Header */}
      <div className="flex items-start justify-between mb-3">
        <div>
          <div className="font-semibold text-sm">{inst.node_name}</div>
          <div className="text-xs text-muted-foreground">
            {inst.instance_type} &middot; {inst.availability_zone}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-medium px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-500">
            {inst.source.toUpperCase()}
          </span>
          {expanded ? (
            <ChevronUp className="h-3.5 w-3.5 text-muted-foreground" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
          )}
        </div>
      </div>

      {/* Metric gauges */}
      <div className="grid grid-cols-3 gap-2">
        {['cpu_util', 'mem_util', 'gpu_util'].map((metric) => {
          const val = m[metric]
          if (!val) return null
          const spark = sparklines?.[inst.node_name + '|' + metric]
          return (
            <div key={metric} className="text-center">
              <div className="text-[11px] text-muted-foreground mb-1">
                {METRIC_LABEL[metric] || metric}
              </div>
              <div className={cn('text-lg font-bold', metricColor(metric, val.avg_value))}>
                {val.avg_value.toFixed(0)}%
              </div>
              {/* Progress bar */}
              <div className="h-1 rounded-full bg-muted mt-1 mx-2">
                <div
                  className={cn('h-full rounded-full transition-all', metricBg(metric, val.avg_value))}
                  style={{ width: `${Math.min(val.avg_value, 100)}%` }}
                />
              </div>
              <Sparkline values={spark} colorClass={metricColor(metric, val.avg_value)} />
            </div>
          )
        })}
      </div>

      {/* Expanded detail */}
      {expanded && (
        <div className="mt-3 pt-3 border-t border-border space-y-2">
          <div className="grid grid-cols-2 gap-1 text-xs">
            {Object.entries(m).map(([name, val]) => (
              <div key={name} className="flex justify-between">
                <span className="text-muted-foreground">{METRIC_LABEL[name] || name}</span>
                <span>
                  {val.unit === 'bytes'
                    ? formatBytes(val.avg_value)
                    : val.avg_value.toFixed(1) + (val.unit === 'percent' ? '%' : '')}
                </span>
              </div>
            ))}
          </div>
          {cost && (
            <div className="text-xs text-yellow-500">
              Cost: ${cost.total_cost.toFixed(2)} / 7d (avg ${cost.avg_daily_cost.toFixed(2)}/day)
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function CostBreakdown({ cost, totalCost }) {
  if (!cost || cost.length === 0) return null

  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <h3 className="text-sm font-semibold mb-3">Cost Breakdown (7 days)</h3>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {cost.map((c) => {
          const name = c.node_name.replace('EC2/', '')
          const pct = totalCost > 0 ? (c.total_cost / totalCost) * 100 : 0
          return (
            <div key={c.node_name}>
              <div className="flex justify-between text-xs mb-1">
                <span>{name}</span>
                <span className="text-yellow-500 font-medium">${c.total_cost.toFixed(2)}</span>
              </div>
              <div className="h-1.5 rounded-full bg-muted overflow-hidden">
                <div
                  className="h-full bg-yellow-500 rounded-full"
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function CloudPage() {
  const { data, loading, error } = useApi('/cloud/summary', { refreshInterval: 30000 })

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin mr-2" />
        Loading cloud metrics...
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex items-center justify-center h-64 text-red-500">
        Error loading cloud data: {error}
      </div>
    )
  }

  if (!data || !data.instances || data.instances.length === 0) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-3">
          <Cloud className="h-6 w-6 text-brand-500" />
          <h1 className="text-2xl font-semibold tracking-tight">Cloud Monitoring</h1>
        </div>
        <div className="rounded-lg border border-border bg-card p-8 text-center text-muted-foreground">
          <p>No cloud metrics found. Enable cloud collectors in nomad.toml or run nomad demo.</p>
        </div>
      </div>
    )
  }

  const { instances, latest, timeseries, cost, summary } = data

  // Group metrics by instance
  const metricsByInstance = {}
  ;(latest || []).forEach((m) => {
    if (!metricsByInstance[m.node_name]) metricsByInstance[m.node_name] = {}
    metricsByInstance[m.node_name][m.metric_name] = m
  })

  // Group cost by instance
  const costByInstance = {}
  ;(cost || []).forEach((c) => {
    costByInstance[c.node_name] = c
  })

  // Sparkline data
  const sparklines = {}
  ;(timeseries || []).forEach((t) => {
    const key = t.node_name + '|' + t.metric_name
    if (!sparklines[key]) sparklines[key] = []
    sparklines[key].push(t.avg_value)
  })

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-3">
        <Cloud className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Cloud Monitoring</h1>
      </div>

      {/* Summary stats */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground mb-1">
            <Server className="h-3.5 w-3.5" />
            Instances
          </div>
          <div className="text-2xl font-bold">{summary.instance_count || 0}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground mb-1">
            <Cpu className="h-3.5 w-3.5" />
            Metrics
          </div>
          <div className="text-2xl font-bold">{(summary.total_metrics || 0).toLocaleString()}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground mb-1">
            <Zap className="h-3.5 w-3.5" />
            Providers
          </div>
          <div className="text-2xl font-bold">{(summary.providers || []).join(', ').toUpperCase() || '—'}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="flex items-center gap-2 text-xs text-muted-foreground mb-1">
            <DollarSign className="h-3.5 w-3.5" />
            7-Day Cost
          </div>
          <div className="text-2xl font-bold text-yellow-500">
            ${(summary.total_cost_7d || 0).toFixed(2)}
          </div>
        </div>
      </div>

      {/* Instance cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {instances.map((inst) => (
          <InstanceCard
            key={inst.node_name}
            inst={inst}
            metrics={metricsByInstance[inst.node_name]}
            costData={costByInstance['EC2/' + inst.node_name]}
            sparklines={sparklines}
          />
        ))}
      </div>

      {/* Cost breakdown */}
      <CostBreakdown cost={cost} totalCost={summary.total_cost_7d || 0} />
    </div>
  )
}

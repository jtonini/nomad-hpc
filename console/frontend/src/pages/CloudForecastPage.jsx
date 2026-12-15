import { useApi } from '@/hooks/useApi'
import {
  TrendingUp, TrendingDown, Minus, Loader2, AlertTriangle, DollarSign,
  ArrowUpRight, ArrowDownRight, AlertCircle, Calendar,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell,
} from 'recharts'

const TOOLTIP_STYLE = {
  backgroundColor: 'hsl(240 10% 6%)',
  border: '1px solid hsl(240 3.7% 15.9%)',
  borderRadius: '0.5rem',
  fontSize: '12px',
  color: '#e2e8f0',
}

// A rising cost is worth a look, not an alarm: amber (the page rules).
const TREND_ICONS = {
  increasing: <ArrowUpRight className="h-4 w-4 text-amber-400" />,
  decreasing: <ArrowDownRight className="h-4 w-4 text-emerald-400" />,
  stable: <Minus className="h-4 w-4 text-muted-foreground" />,
}

const TREND_COLORS = {
  increasing: 'text-amber-400',
  decreasing: 'text-emerald-400',
  stable: 'text-muted-foreground',
}

const usd = (v) => `$${Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

// One instance: a plain card (amber edge when its cost jumped), the two
// forecasts as one line rather than boxes inside the box.
function ForecastCard({ forecast }) {
  const trendColor = TREND_COLORS[forecast.trend] || 'text-muted-foreground'

  return (
    <div className={cn(
      'rounded-lg border border-border bg-card p-4 space-y-2',
      forecast.anomaly_detected && 'border-l-4 border-l-amber-500'
    )}>
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm font-medium">{forecast.entity}</div>
          <div className="text-xs text-muted-foreground">{usd(forecast.current_daily_avg)} a day on average</div>
        </div>
        <div className="flex items-center gap-1.5">
          {TREND_ICONS[forecast.trend]}
          <span className={cn('text-sm font-medium', trendColor)}>
            {forecast.trend_pct > 0 ? '+' : ''}{forecast.trend_pct}%/day
          </span>
        </div>
      </div>

      {/* Projections */}
      <div className="text-sm">
        <span className="text-muted-foreground">Next 7 days</span> <span className="font-semibold tabular-nums">{usd(forecast.forecast_7d)}</span>
        <span className="text-muted-foreground"> · next 30 days</span> <span className="font-semibold tabular-nums">{usd(forecast.forecast_30d)}</span>
      </div>

      {/* A cost spike */}
      {forecast.anomaly_detected && (
        <div className="flex items-start gap-2 text-xs">
          <AlertCircle className="h-4 w-4 text-amber-400 shrink-0" />
          <span>{forecast.anomaly_detail}</span>
        </div>
      )}
    </div>
  )
}

export function CloudForecastPage() {
  const { data, loading, error } = useApi('/cloud-analytics/forecast')
  const { data: reportData } = useApi('/cloud-analytics/report')

  const forecasts = data?.forecasts || []
  const report = reportData?.report

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Computing forecasts...</div>
  }

  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  // Totals
  const total7d = forecasts.reduce((s, f) => s + f.forecast_7d, 0)
  const total30d = forecasts.reduce((s, f) => s + f.forecast_30d, 0)
  const totalDaily = forecasts.reduce((s, f) => s + f.current_daily_avg, 0)
  const anomalyCount = forecasts.filter(f => f.anomaly_detected).length
  const increasingCount = forecasts.filter(f => f.trend === 'increasing').length

  // Chart data for 30-day forecast per instance
  const chartData = forecasts
    .sort((a, b) => b.forecast_30d - a.forecast_30d)
    .map(f => ({
      name: f.entity,
      forecast: f.forecast_30d,
      daily: f.current_daily_avg,
      trend: f.trend,
    }))

  const barColor = (trend) =>
    trend === 'increasing' ? '#f59e0b' : trend === 'decreasing' ? '#22c55e' : '#6366f1'

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Calendar className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Cloud cost forecast</h1>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground flex items-center gap-1">
            <DollarSign className="h-3 w-3" /> A day, on average
          </div>
          <div className="text-2xl font-bold mt-1">{usd(totalDaily)}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">Next 7 days, forecast</div>
          <div className="text-2xl font-bold mt-1">{usd(total7d)}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">Next 30 days, forecast</div>
          <div className="text-2xl font-bold mt-1">{usd(total30d)}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">Cost spikes</div>
          <div className="flex items-center gap-3 mt-1">
            {anomalyCount > 0 ? (
              <span className="text-2xl font-bold text-amber-400">{anomalyCount}</span>
            ) : (
              <span className="text-2xl font-bold">None</span>
            )}
          </div>
          {increasingCount > 0 && (
            <div className="text-xs text-muted-foreground mt-0.5">{increasingCount} {increasingCount === 1 ? 'instance' : 'instances'} costing more each day</div>
          )}
        </div>
      </div>

      {/* 30-day forecast chart */}
      <div className="rounded-lg border border-border bg-card p-4">
        <h2 className="text-base font-semibold mb-3">Each instance, the next 30 days</h2>
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} layout="vertical" margin={{ left: 16, right: 20, bottom: 8 }}>
              <XAxis type="number" tick={{ fontSize: 12, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                tickFormatter={v => `$${v}`} height={36} label={{ value: 'forecast cost, next 30 days (USD)', position: 'insideBottom', offset: -4, style: { fontSize: 12, fill: '#94a3b8' } }} />
              <YAxis type="category" dataKey="name" width={100} tick={{ fontSize: 12, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                label={{ value: 'instance', angle: -90, position: 'insideLeft', style: { fontSize: 12, fill: '#94a3b8', textAnchor: 'middle' } }} />
              <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }}
                formatter={v => [usd(v), 'next 30 days']} />
              <Bar dataKey="forecast" radius={[0, 4, 4, 0]} name="next 30 days">
                {chartData.map((entry, i) => (
                  <Cell key={i} fill={barColor(entry.trend)} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="flex gap-4 mt-2 text-xs text-muted-foreground">
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-amber-500" /> Increasing</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-emerald-500" /> Decreasing</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-brand-500" /> Stable</span>
        </div>
      </div>

      {/* Savings opportunity */}
      {report && report.waste_usd > 0 && (
        <div className="rounded-lg border border-border border-l-4 border-l-emerald-500 bg-card p-4">
          <div className="flex items-center gap-2">
            <TrendingDown className="h-5 w-5 text-emerald-400" />
            <span className="text-sm font-medium">Smaller types would save</span>
          </div>
          <div className="text-sm text-muted-foreground mt-1">
            <span className="text-foreground font-semibold">{usd(report.waste_usd)}/week</span> ({report.waste_pct}% of what is spent now),
            about <span className="text-foreground font-semibold">{usd(report.waste_usd * 4.3)}</span> over 30 days. Which ones: Analytics.
          </div>
        </div>
      )}

      {/* Per-instance forecasts */}
      <h2 className="text-base font-semibold">Each instance</h2>
      <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
        {forecasts.sort((a, b) => b.forecast_30d - a.forecast_30d).map(f => (
          <ForecastCard key={f.entity} forecast={f} />
        ))}
      </div>
    </div>
  )
}

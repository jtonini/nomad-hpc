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

const TREND_ICONS = {
  increasing: <ArrowUpRight className="h-4 w-4 text-red-400" />,
  decreasing: <ArrowDownRight className="h-4 w-4 text-emerald-400" />,
  stable: <Minus className="h-4 w-4 text-muted-foreground" />,
}

const TREND_COLORS = {
  increasing: 'text-red-400',
  decreasing: 'text-emerald-400',
  stable: 'text-muted-foreground',
}

function ForecastCard({ forecast }) {
  const trendColor = TREND_COLORS[forecast.trend] || 'text-muted-foreground'

  return (
    <div className={cn(
      'rounded-lg border bg-card p-4 space-y-3',
      forecast.anomaly_detected ? 'border-red-500/30 bg-red-500/5' : 'border-border'
    )}>
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm font-medium">{forecast.entity}</div>
          <div className="text-xs text-muted-foreground">Daily avg: ${forecast.current_daily_avg}</div>
        </div>
        <div className="flex items-center gap-1.5">
          {TREND_ICONS[forecast.trend]}
          <span className={cn('text-sm font-medium', trendColor)}>
            {forecast.trend_pct > 0 ? '+' : ''}{forecast.trend_pct}%/day
          </span>
        </div>
      </div>

      {/* Projections */}
      <div className="grid grid-cols-2 gap-3">
        <div className="rounded-md border border-border p-2.5 text-center">
          <div className="text-[10px] text-muted-foreground uppercase tracking-wider">7-Day</div>
          <div className="text-lg font-bold mt-0.5">${forecast.forecast_7d.toLocaleString()}</div>
        </div>
        <div className="rounded-md border border-border p-2.5 text-center">
          <div className="text-[10px] text-muted-foreground uppercase tracking-wider">30-Day</div>
          <div className="text-lg font-bold mt-0.5">${forecast.forecast_30d.toLocaleString()}</div>
        </div>
      </div>

      {/* Anomaly alert */}
      {forecast.anomaly_detected && (
        <div className="flex items-start gap-2 rounded-md bg-red-500/10 border border-red-500/20 px-3 py-2">
          <AlertCircle className="h-4 w-4 text-red-400 shrink-0 mt-0.5" />
          <div className="text-xs text-red-400">{forecast.anomaly_detail}</div>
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
    trend === 'increasing' ? '#ef4444' : trend === 'decreasing' ? '#22c55e' : '#6366f1'

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Calendar className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Cloud Cost Forecast</h1>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground flex items-center gap-1">
            <DollarSign className="h-3 w-3" /> Daily Average
          </div>
          <div className="text-2xl font-bold mt-1">${totalDaily.toFixed(2)}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">7-Day Forecast</div>
          <div className="text-2xl font-bold mt-1">${total7d.toLocaleString()}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">30-Day Forecast</div>
          <div className="text-2xl font-bold mt-1">${total30d.toLocaleString()}</div>
        </div>
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="text-xs text-muted-foreground">Alerts</div>
          <div className="flex items-center gap-3 mt-1">
            {anomalyCount > 0 ? (
              <span className="text-lg font-bold text-red-400">{anomalyCount} anomalies</span>
            ) : (
              <span className="text-lg font-bold text-emerald-400">All normal</span>
            )}
          </div>
          {increasingCount > 0 && (
            <div className="text-xs text-amber-400 mt-0.5">{increasingCount} trending up</div>
          )}
        </div>
      </div>

      {/* 30-day forecast chart */}
      <div className="rounded-lg border border-border bg-card p-4">
        <h3 className="text-sm font-medium mb-3">30-Day Cost Forecast by Instance</h3>
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} layout="vertical" margin={{ left: 16, right: 20, bottom: 8 }}>
              <XAxis type="number" tick={{ fontSize: 11, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                tickFormatter={v => `$${v}`} height={36} label={{ value: 'forecast cost, next 30 days (USD)', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
              <YAxis type="category" dataKey="name" width={100} tick={{ fontSize: 11, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                label={{ value: 'instance', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
              <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }}
                formatter={v => [`$${v.toFixed(2)}`, '30d Forecast']} />
              <Bar dataKey="forecast" radius={[0, 4, 4, 0]} name="30d Forecast">
                {chartData.map((entry, i) => (
                  <Cell key={i} fill={barColor(entry.trend)} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="flex gap-4 mt-2 text-[10px] text-muted-foreground">
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-red-500" /> Increasing</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-emerald-500" /> Decreasing</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-brand-500" /> Stable</span>
        </div>
      </div>

      {/* Savings opportunity */}
      {report && report.waste_usd > 0 && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4">
          <div className="flex items-center gap-2">
            <TrendingDown className="h-5 w-5 text-emerald-400" />
            <span className="text-sm font-medium">Optimization Opportunity</span>
          </div>
          <div className="text-xs text-muted-foreground mt-1">
            Right-sizing could save <span className="text-emerald-400 font-bold">${report.waste_usd}/week</span> ({report.waste_pct}% of current spending).
            30-day projected savings: <span className="text-emerald-400 font-bold">${(report.waste_usd * 4.3).toFixed(2)}</span>
          </div>
        </div>
      )}

      {/* Per-instance forecasts */}
      <h3 className="text-sm font-medium">Per-Instance Forecasts</h3>
      <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
        {forecasts.sort((a, b) => b.forecast_30d - a.forecast_30d).map(f => (
          <ForecastCard key={f.entity} forecast={f} />
        ))}
      </div>
    </div>
  )
}

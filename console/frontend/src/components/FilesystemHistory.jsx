// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// One filesystem's history (fix 53): how full it was each day, as its site's
// df readings say, and the trend the Dashboard's growth and "full in" come
// from. Aggregate capacity only. Diagnostics > Storage and Alerts show it.
import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import {
  CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { fmtBytes } from '@/lib/disks'

const WINDOWS = [30, 90, 365]
const AXIS = { fontSize: 11, fill: '#94a3b8' }
const TOOLTIP_STYLE = { backgroundColor: 'hsl(240 10% 3.9%)', border: '1px solid hsl(240 3.7% 15.9%)',
                        borderRadius: 6, fontSize: 12 }

function growthText(d) {
  if (d.growth_bytes_per_day == null) {
    return `too little history for a trend (${d.trend_days || 0} of the 7 days it needs)`
  }
  const month = d.growth_bytes_per_day * 30
  const total = d.latest?.total_bytes || 0
  if (total && Math.abs(month) < 0.001 * total) return 'steady over the last 30 days'
  return `${month > 0 ? 'growing' : 'shrinking'} about ${fmtBytes(Math.abs(month))} per 30 days`
}

function fullText(d) {
  if (d.growth_bytes_per_day == null) return null
  if (d.days_until_full != null) {
    const n = d.days_until_full
    return `full in ~${n < 60 ? `${n} days` : `${Math.round(n / 30)} months`} at that rate`
  }
  if (d.full_beyond_horizon) return 'full in over 2 years at that rate'
  return 'not filling'
}

// note: what to say about who holds the space (default: not known here).
export function FilesystemHistory({ site, path, compact = false, note }) {
  const [days, setDays] = useState(30)
  const q = new URLSearchParams({ path, days: String(days), ...(site ? { site } : {}) })
  const { data, loading, error } = useApi(path ? `/dashboard/filesystem?${q}` : null, { enabled: !!path })
  const points = data?.points || []
  const latest = data?.latest

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <div className="text-sm font-medium">
            <span className="font-mono">{path}</span>
            {site && <span className="text-muted-foreground"> on <span className="font-mono">{site}</span></span>}
          </div>
          <div className="text-xs text-muted-foreground">How full it has been, day by day (the site's own df readings)</div>
        </div>
        <div className="flex rounded-md border border-border overflow-hidden text-xs">
          {WINDOWS.map((d) => (
            <button key={d} onClick={() => setDays(d)}
                    className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', d === days
                      ? 'bg-brand-500/20 text-foreground font-medium' : 'text-muted-foreground hover:text-foreground')}>
              {d} days
            </button>
          ))}
        </div>
      </div>
      {loading && !data && <Loader2 className="h-4 w-4 animate-spin mx-auto my-6" />}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data && !latest && (
        <p className="text-sm text-muted-foreground">No readings of this filesystem.</p>
      )}
      {latest && (
        <>
          <p className="text-sm">
            {latest.used_percent != null ? `${Number(latest.used_percent).toFixed(1)}% full` : 'Used'}:{' '}
            {fmtBytes(latest.used_bytes)} of {fmtBytes(latest.total_bytes)}, {fmtBytes(latest.available_bytes)} free
            {latest.age_hours != null && latest.age_hours > 2 && (
              <span className="text-amber-400"> (last reading {Math.round(latest.age_hours)} h ago)</span>
            )}
            . {growthText(data)[0].toUpperCase() + growthText(data).slice(1)}
            {fullText(data) ? `; ${fullText(data)}` : ''}.
          </p>
          {points.length > 1 ? (
            <div className={compact ? 'h-44' : 'h-56'}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={points} margin={{ left: 8, right: 12, bottom: 8, top: 4 }}>
                  <CartesianGrid stroke="#334155" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="day" tick={AXIS} height={36} minTickGap={24}
                         tickFormatter={(d) => String(d).slice(5)}
                         label={{ value: 'day', position: 'insideBottom', offset: -4, style: AXIS }} />
                  <YAxis domain={[0, 100]} tick={AXIS} width={44}
                         label={{ value: 'used (%)', angle: -90, position: 'insideLeft',
                                  style: { ...AXIS, textAnchor: 'middle' } }} />
                  <ReferenceLine y={80} stroke="#f59e0b" strokeDasharray="4 4" />
                  <ReferenceLine y={95} stroke="#ef4444" strokeDasharray="4 4" />
                  <Tooltip contentStyle={TOOLTIP_STYLE} labelStyle={{ color: '#e2e8f0' }}
                           formatter={(v, _n, item) => [`${v}% (${fmtBytes(item.payload.used_bytes)})`, 'used, daily average']} />
                  <Line type="monotone" dataKey="used_percent" stroke="#6366f1" strokeWidth={2} dot={points.length < 40} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">One day of readings in the last {days} days: no line to draw yet.</p>
          )}
          <p className="text-[11px] text-muted-foreground">
            Daily averages. The dashed lines are nomad's alert thresholds (80% warning, 95% critical).
            Growth and "full in" follow the last 30 days' trend, as on the Dashboard.
          </p>
          <div className="text-[11px] text-muted-foreground">
            {note ?? "Who holds the space isn't known: nomad-storage.sh doesn't read this filesystem."}
          </div>
        </>
      )}
    </div>
  )
}

// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// A person's scores week by week (fix 121), on How I'm doing and on a PI's or
// staff's page for one person: shown once there are enough weeks to read a
// direction in (MIN_WEEKS), since two or three points say little that the
// change beside each score doesn't. Drawn from nomad's trajectory windows.
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend,
} from 'recharts'
import { InfoTip } from '@/components/common/InfoTip'
import { DIM_COLORS, DIM_NAMES, plural } from '@/components/Scores'
import { weeksHelp } from '@/lib/help'

export const MIN_WEEKS = 4

const TOOLTIP_STYLE = {
  backgroundColor: 'hsl(240 10% 6%)',
  border: '1px solid hsl(240 3.7% 15.9%)',
  borderRadius: '0.5rem',
  fontSize: '12px',
  color: '#e2e8f0',
}

// traj: nomad's trajectory ({ windows: [{ start, job_count, overall, scores }] });
// dims: the dimensions to draw, in order. Nothing under MIN_WEEKS weeks.
export function WeekChart({ traj, dims, days = 90 }) {
  const windows = traj?.windows || []
  if (windows.length < MIN_WEEKS) return null
  const chart = windows.map((w) => ({ label: w.start, jobs: w.job_count, overall: w.overall, ...w.scores }))
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <h3 className="flex items-center gap-1 text-sm font-medium">
        Week by week
        <InfoTip label="What each point is">{weeksHelp(days)}</InfoTip>
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">Each point is a week with measured jobs; hover for how many.</p>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chart} margin={{ left: 8, right: 8, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="hsl(240 3.7% 15.9%)" />
            <XAxis dataKey="label" tick={{ fontSize: 10, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                   height={36} label={{ value: 'week', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
            <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                   label={{ value: 'score (0–100)', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
            <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }}
                     labelFormatter={(label, items) => `Week of ${label} · ${plural(items?.[0]?.payload?.jobs || 0, 'job')}`}
                     formatter={(v, key) => [Math.round(v), key]} />
            <Legend />
            <Line type="monotone" dataKey="overall" name="Overall" stroke="#e2e8f0" strokeWidth={2.5} dot={{ r: 3 }} />
            {dims.map((d) => (
              <Line key={d} type="monotone" dataKey={d} name={DIM_NAMES[d]} stroke={DIM_COLORS[d]}
                    strokeWidth={1.5} dot={false} connectNulls />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

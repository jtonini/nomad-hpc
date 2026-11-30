import { useState } from 'react'
import {
  TrendingUp, TrendingDown, Minus, RefreshCw, AlertTriangle, Info,
  Shield, Crosshair, Users, BarChart3, Activity
} from 'lucide-react'
import {
  RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar,
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  BarChart, Bar, Cell, Legend,
} from 'recharts'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'

// One site at a time. Diversity is by person, which can always be counted;
// the group analyses (niche overlap, correlations between groups) appear only
// when each job can be placed in one group, and otherwise the page says why.

/* ── colour palette (Okabe-Ito inspired, muted for dark UI) ────────── */
const PAL = {
  teal: '#00BACF',
  orange: '#B64326',
  green: '#22c55e',
  amber: '#f59e0b',
  red: '#ef4444',
  blue: '#3b82f6',
  purple: '#8b5cf6',
  slate: '#64748b',
}

const pressureColor = { low: PAL.green, moderate: PAL.amber, high: PAL.orange, critical: PAL.red }
const trendIcon = { increasing: TrendingUp, decreasing: TrendingDown, stable: Minus }
const WINDOWS = [[24, '24 hours'], [168, '7 days'], [720, '30 days']]
const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(0)}%`)
const words = (s) => (s || '').replace(/_/g, ' ')
const SHORT = { cpu: 'CPU', memory: 'Memory', gpu: 'GPU', queue: 'Queue', io: 'Disk' }
const hoursSince = (iso) => (iso ? Math.max(0, (Date.now() - new Date(iso).getTime()) / 3.6e6) : 0)

/* ── tiny helpers ──────────────────────────────────────────────────── */
function MetricCard({ icon: Icon, label, value, sub, color, warn, info }) {
  return (
    <div className={`rounded-lg border bg-card p-4 ${warn ? 'border-amber-500/40' : 'border-border'}`}>
      <div className="flex items-center gap-2 mb-2">
        <Icon className="h-4 w-4 shrink-0" style={{ color: color || PAL.teal }} />
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">{label}</span>
        {info && <InfoTip label={`What "${label}" means`}>{info}</InfoTip>}
      </div>
      <div className="text-2xl font-bold" style={{ color: color || 'inherit' }}>{value}</div>
      {sub && <div className="text-xs text-muted-foreground mt-1">{sub}</div>}
    </div>
  )
}

function SectionHeader({ icon: Icon, title, children }) {
  return (
    <div className="flex items-center justify-between mb-4 mt-8">
      <div className="flex items-center gap-2">
        <Icon className="h-5 w-5" style={{ color: PAL.teal }} />
        <h2 className="text-lg font-semibold">{title}</h2>
      </div>
      {children}
    </div>
  )
}

function Segmented({ options, value, onChange }) {
  return (
    <div className="flex flex-wrap rounded-md border border-border overflow-hidden text-xs">
      {options.map(([v, label]) => (
        <button key={v} onClick={() => onChange(v)}
                className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', v === value
                  ? 'bg-brand-500/20 text-foreground font-medium'
                  : 'text-muted-foreground hover:text-foreground')}>
          {label}
        </button>
      ))}
    </div>
  )
}

/* ── Diversity by person ───────────────────────────────────────────── */
function DiversitySection({ data }) {
  if (!data || data.error || data.available === false) return null
  const { current, trend, trend_direction, fragility_warning, fragility_detail } = data
  const TIcon = trendIcon[trend_direction] || Minus

  const trendData = (trend || [])
    .filter(t => t.richness > 0)
    .map(t => ({
      date: t.window_end?.slice(5, 10) || '',
      "H'": +t.shannon_h.toFixed(3),
      "D": +t.simpson_d.toFixed(3),
    }))

  const all = Object.entries(current?.category_counts || {}).sort((a, b) => b[1] - a[1])
  const top = all.slice(0, 8).map(([name, count]) => ({ name, count }))
  const rest = all.slice(8).reduce((s, [, c]) => s + c, 0)
  if (rest) top.push({ name: `${all.length - 8} others`, count: rest })
  const total = all.reduce((s, [, c]) => s + c, 0)
  const colors = [PAL.teal, PAL.blue, PAL.purple, PAL.orange, PAL.green, PAL.amber, PAL.red, PAL.slate, PAL.slate]

  return (
    <div>
      <SectionHeader icon={BarChart3} title="Workload Diversity, by person">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <TIcon className="h-3.5 w-3.5" />
          <span className="capitalize">{words(trend_direction)}</span>
        </div>
      </SectionHeader>

      {fragility_warning && (
        <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/5 p-3 mb-4">
          <AlertTriangle className="h-4 w-4 text-amber-500 mt-0.5 shrink-0" />
          <span className="text-sm">{fragility_detail}</span>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
        <MetricCard icon={BarChart3} label="Shannon H'" value={current?.shannon_h?.toFixed(3) ?? '—'}
          info="Shannon's H': how evenly the window's jobs are spread over the people who ran them, −Σ p·ln p, where p is each person's share of the jobs. 0 when one person ran them all; it grows with more people sharing more evenly (ln of the number of people at most)." />
        <MetricCard icon={BarChart3} label="Simpson D" value={current?.simpson_d?.toFixed(3) ?? '—'}
          info="Simpson's D (Gini–Simpson): the chance that two jobs picked at random belong to different people, 1 − Σ p². 0 when one person ran everything; near 1 when many people each ran a little." />
        <MetricCard icon={BarChart3} label="Evenness J" value={current?.evenness_j?.toFixed(3) ?? '—'}
          info="Pielou's evenness J: Shannon's H' divided by its largest possible value for this many people (ln of the number of people). 1 when everyone ran the same number of jobs, lower the more one person dominates. With a single person it shows 1: there is no one to be uneven with." />
        <MetricCard icon={Users} label="People" value={current?.richness || 0}
          sub={total ? `${total.toLocaleString()} jobs; the busiest ran ${pct(current?.dominant_proportion)}` : 'No jobs in this window'} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Jobs by person</h3>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={top} layout="vertical" margin={{ left: 16, right: 30, bottom: 8 }}>
              <XAxis type="number" tick={{ fontSize: 11, fill: '#94a3b8' }} height={36} label={{ value: 'jobs', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
              <YAxis type="category" dataKey="name" tick={{ fontSize: 11, fill: '#94a3b8' }} width={90} label={{ value: 'person', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
              <Tooltip
                contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6 }}
                labelStyle={{ color: '#e2e8f0' }}
                formatter={(v) => [`${v} jobs (${(v / total * 100).toFixed(1)}%)`, 'Jobs']}
              />
              <Bar dataKey="count" radius={[0, 4, 4, 0]}>
                {top.map((_, i) => (
                  <Cell key={i} fill={colors[i % colors.length]} fillOpacity={0.8} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Diversity by week</h3>
          {trendData.length > 1 ? (
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={trendData} margin={{ left: 8, right: 10, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#94a3b8' }} height={36} label={{ value: 'week', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
                <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} label={{ value: 'index (H′, D)', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
                <Tooltip contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6 }} />
                <Line type="monotone" dataKey="H'" stroke={PAL.teal} strokeWidth={2} dot={{ r: 3 }} />
                <Line type="monotone" dataKey="D" stroke={PAL.blue} strokeWidth={2} dot={{ r: 3 }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex items-center justify-center h-[220px] text-sm text-muted-foreground">
              Not enough weeks with jobs for a trend
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

/* ── Niche overlap section ─────────────────────────────────────────── */
function NicheSection({ data }) {
  if (!data || data.error || data.available === false) return null
  const { profiles, overlap_matrix, high_overlap_pairs, contention_risk_count } = data

  const names = (profiles || []).map(p => p.name)

  return (
    <div>
      <SectionHeader icon={Crosshair} title="Niche Overlap">
        <div className="flex gap-3 text-xs">
          <span className="text-red-400">{contention_risk_count?.high || 0} high</span>
          <span className="text-amber-400">{contention_risk_count?.moderate || 0} moderate</span>
        </div>
      </SectionHeader>

      <div className="grid grid-cols-2 gap-4">
        {/* Overlap heatmap */}
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Overlap Matrix</h3>
          <div className="overflow-x-auto">
            <table className="text-xs w-full">
              <thead>
                <tr>
                  <th className="p-1 text-left text-muted-foreground"></th>
                  {names.map(n => (
                    <th key={n} className="p-1 text-center text-muted-foreground font-normal truncate max-w-[60px]" title={n}>
                      {n.slice(0, 8)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {names.map(row => (
                  <tr key={row}>
                    <td className="p-1 text-muted-foreground truncate max-w-[80px]" title={row}>{row.slice(0, 10)}</td>
                    {names.map(col => {
                      if (row === col) return <td key={col} className="p-1 text-center text-muted-foreground/30">—</td>
                      const key = `${row}|${col}`
                      const val = overlap_matrix?.[key]
                      if (val === undefined) return <td key={col} className="p-1 text-center">—</td>
                      const intensity = Math.min(val, 1)
                      const bg = intensity >= 0.8 ? 'rgba(239,68,68,0.3)'
                        : intensity >= 0.6 ? 'rgba(245,158,11,0.2)'
                        : 'transparent'
                      return (
                        <td key={col} className="p-1 text-center font-mono" style={{ background: bg }}>
                          {val.toFixed(2)}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* High overlap pairs list */}
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Contention Risk Pairs</h3>
          <div className="space-y-2 max-h-[300px] overflow-y-auto">
            {(high_overlap_pairs || []).length === 0 && (
              <div className="text-sm text-muted-foreground">No high-overlap pairs detected</div>
            )}
            {(high_overlap_pairs || []).map((p, i) => (
              <div key={i} className="flex items-center justify-between rounded border border-border/50 px-3 py-2">
                <div className="flex items-center gap-2">
                  <span className={`inline-block w-2 h-2 rounded-full ${p.contention_risk === 'high' ? 'bg-red-500' : 'bg-amber-500'}`} />
                  <span className="text-sm">{p.group_a} <span className="text-muted-foreground mx-1">↔</span> {p.group_b}</span>
                </div>
                <span className="text-sm font-mono font-medium" style={{ color: p.overlap >= 0.8 ? PAL.red : PAL.amber }}>
                  {p.overlap.toFixed(2)}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── Capacity section ──────────────────────────────────────────────── */
function CapacitySection({ data }) {
  if (!data || data.error || !(data.dimensions || []).length) return null
  const { dimensions, overall_pressure, binding_constraint, summary } = data

  const radarData = dimensions.map(d => ({
    dimension: SHORT[d.dimension] || d.label,
    utilization: +(d.current_utilization * 100).toFixed(1),
    fullMark: 100,
  }))
  const barData = dimensions.map(d => ({
    name: SHORT[d.dimension] || d.label,
    label: d.label,
    utilization: +(d.current_utilization * 100).toFixed(1),
    isBinding: d.is_binding,
  }))

  return (
    <div>
      <SectionHeader icon={Activity} title="Carrying Capacity">
        <span className="text-xs font-bold px-2 py-1 rounded"
          style={{ color: pressureColor[overall_pressure], background: pressureColor[overall_pressure] + '15' }}>
          {overall_pressure?.toUpperCase()}
        </span>
      </SectionHeader>

      <div className="text-sm text-muted-foreground mb-4">
        {summary} CPU and memory are what Slurm has allocated on nodes that can take jobs; GPU is
        measured use; disk is the busiest device. Latest hour.
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Resource Dimensions</h3>
          <ResponsiveContainer width="100%" height={280}>
            <RadarChart data={radarData}>
              <PolarGrid stroke="#334155" />
              <PolarAngleAxis dataKey="dimension" tick={{ fontSize: 11, fill: '#94a3b8' }} />
              <PolarRadiusAxis angle={90} domain={[0, 100]} tick={{ fontSize: 10, fill: '#64748b' }} />
              <Radar name="Utilization" dataKey="utilization" stroke={PAL.teal} fill={PAL.teal} fillOpacity={0.2} strokeWidth={2} />
            </RadarChart>
          </ResponsiveContainer>
        </div>

        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Utilization by Dimension</h3>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={barData} margin={{ left: 8, right: 10, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#94a3b8' }} interval={0} height={36} label={{ value: 'dimension', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#94a3b8' }} label={{ value: 'utilization (%)', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
              <Tooltip contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6 }}
                formatter={(v, _, props) => [`${v}%`, props.payload.label]} />
              <Bar dataKey="utilization" radius={[4, 4, 0, 0]}>
                {barData.map((d, i) => (
                  <Cell key={i} fill={d.isBinding ? PAL.red : d.utilization > 75 ? PAL.amber : PAL.teal} fillOpacity={0.8} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="text-xs text-center text-muted-foreground mt-2">
            {binding_constraint
              ? <>Binding constraint: <span className="text-red-400 font-medium">{binding_constraint}</span></>
              : 'Nothing at 75% or more, so nothing binds'}
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── Resilience section ────────────────────────────────────────────── */
function ResilienceSection({ data }) {
  if (!data || data.error) return null
  const { resilience_score, resilience_trend, median_recovery_hours, disturbances, summary, drains } = data
  const counted = (disturbances || []).filter(d => d.event_type !== 'node_drain')
  const scoreColor = resilience_score == null ? PAL.slate
    : resilience_score >= 80 ? PAL.green : resilience_score >= 50 ? PAL.amber : PAL.red

  const eventData = (disturbances || []).slice(-20).map(d => ({
    date: d.onset?.slice(5, 16).replace('T', ' ') || '',
    recovery: +(d.recovery_hours ?? hoursSince(d.onset)).toFixed(1),
    ongoing: d.recovery_hours == null,
    severity: d.severity,
    type: d.event_type,
    detail: d.detail,
  }))

  return (
    <div>
      <SectionHeader icon={Shield} title="System Resilience" />
      <div className="text-sm text-muted-foreground mb-4">{summary}</div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
        <MetricCard icon={Shield} label="Resilience Score"
          value={resilience_score == null ? '—' : `${resilience_score.toFixed(0)}/100`}
          color={scoreColor} sub={resilience_score == null ? 'Nothing to read' : `Trend: ${words(resilience_trend)}`} />
        <MetricCard icon={Activity} label="Median Recovery"
          value={median_recovery_hours != null ? `${median_recovery_hours.toFixed(1)}h` : '—'}
          sub="Back to service or to the usual failure rate" />
        <MetricCard icon={AlertTriangle} label="Disturbances" value={counted.length}
          sub={drains ? `${drains} drain${drains === 1 ? '' : 's'} listed, not scored` : 'Node failures and failure spikes'} />
      </div>

      {eventData.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Hours to recover (drains in grey; ongoing events to now)</h3>
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={eventData} margin={{ left: 0, right: 10 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
              <XAxis dataKey="date" tick={{ fontSize: 10, fill: '#94a3b8' }} angle={-30} textAnchor="end" height={64}
                     label={{ value: 'when it began', position: 'insideBottom', offset: 0, style: { fontSize: 11, fill: '#94a3b8' } }} />
              <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} label={{ value: 'hours to recover', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
              <Tooltip contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6 }}
                formatter={(v, _, props) => [`${v}h${props.payload.ongoing ? ' so far (ongoing)' : ''}`,
                                             props.payload.detail || props.payload.type]}
                labelFormatter={(l) => `Onset: ${l}`} />
              <Bar dataKey="recovery" radius={[4, 4, 0, 0]}>
                {eventData.map((d, i) => (
                  <Cell key={i} fill={d.type === 'node_drain' ? PAL.slate
                    : d.severity === 'major' ? PAL.red : d.severity === 'moderate' ? PAL.amber : PAL.teal} fillOpacity={0.7} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}

/* ── Externality section ───────────────────────────────────────────── */
function ExternalitySection({ data }) {
  if (!data || data.error || data.available === false) return null
  const { group_profiles, edges, summary } = data

  const profileData = (group_profiles || []).map(p => ({
    name: p.group_name,
    imposed: +p.imposed_score.toFixed(2),
    received: +(-p.received_score).toFixed(2),
    net: +p.net_score.toFixed(2),
  }))

  return (
    <div>
      <SectionHeader icon={Users} title="Inter-Group Correlations" />

      <div className="text-sm text-muted-foreground mb-4">{summary}</div>

      <div className="grid grid-cols-2 gap-4">
        {/* Net externality bar chart */}
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Resource use vs. others' failures, by group</h3>
          {profileData.length > 0 ? (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={profileData} layout="vertical" margin={{ left: 16, right: 30, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                <XAxis type="number" tick={{ fontSize: 11, fill: '#94a3b8' }} height={36} label={{ value: 'score: resource side (+), failure side (−)', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
                <YAxis type="category" dataKey="name" tick={{ fontSize: 11, fill: '#94a3b8' }} width={90} label={{ value: 'group', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
                <Tooltip contentStyle={{ background: '#1e293b', border: '1px solid #334155', borderRadius: 6 }} />
                <Bar dataKey="imposed" name="Resource side" fill={PAL.red} fillOpacity={0.6} stackId="ext" />
                <Bar dataKey="received" name="Failure side" fill={PAL.blue} fillOpacity={0.6} stackId="ext" />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex items-center justify-center h-[220px] text-sm text-muted-foreground">
              Insufficient data
            </div>
          )}
        </div>

        {/* Impact edges list */}
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium text-muted-foreground mb-3">Correlations (not proof of cause)</h3>
          <div className="space-y-2 max-h-[250px] overflow-y-auto">
            {(edges || []).length === 0 && (
              <div className="text-sm text-muted-foreground">No inter-group correlations above the threshold</div>
            )}
            {(edges || []).map((e, i) => (
              <div key={i} className="rounded border border-border/50 px-3 py-2">
                <div className="flex items-center justify-between">
                  <span className="text-sm">
                    <span className="text-red-400">{e.source_group}</span>
                    <span className="text-muted-foreground mx-2">→</span>
                    <span className="text-blue-400">{e.target_group}</span>
                  </span>
                  <span className="text-xs font-mono text-amber-400">r={e.impact_score.toFixed(2)}</span>
                </div>
                <div className="text-xs text-muted-foreground mt-1">{e.detail}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── Main page ─────────────────────────────────────────────────────── */
export default function DynamicsPage() {
  const [hours, setHours] = useState(168)
  const [site, setSite] = useState(null)
  const query = `/dynamics/?hours=${hours}${site ? `&site=${encodeURIComponent(site)}` : ''}`
  const { data, loading, error, refetch } = useApi(query)

  const sites = data?.sites || []
  const shownSite = data?.site || site

  const header = (
    <div className="flex flex-wrap items-start justify-between gap-3 mb-6">
      <div>
        <h1 className="text-2xl font-bold">System Dynamics</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Ecological and economic frameworks applied to {shownSite ? <span className="text-foreground">{shownSite}</span> : 'cluster usage'}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {sites.length > 1 && (
          <Segmented options={sites.map((s) => [s, s])} value={shownSite} onChange={setSite} />
        )}
        <Segmented options={WINDOWS} value={hours} onChange={setHours} />
        <button onClick={refetch} title="Refresh"
          className="rounded-md border border-border bg-background p-1.5 hover:bg-accent">
          <RefreshCw className={cn('h-4 w-4', loading && 'animate-spin')} />
        </button>
      </div>
    </div>
  )

  if (loading && !data) {
    return (
      <div className="p-6 max-w-7xl">
        {header}
        <div className="flex items-center justify-center h-64">
          <RefreshCw className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      </div>
    )
  }

  if (error || !data || data.error) {
    return (
      <div className="p-6 max-w-7xl">
        {header}
        <div className="rounded-lg border border-red-500/30 bg-red-500/5 p-4 text-sm text-red-400">
          {data?.error || error || 'Failed to load dynamics data'}
        </div>
      </div>
    )
  }

  const byUser = data.diversity_by_user || {}
  const cap = data.capacity || {}
  const busiest = (cap.dimensions || []).find(d => d.dimension === cap.busiest)
  const res = data.resilience || {}
  const groupsOff = data.niche?.available === false || data.diversity?.available === false
  const groupReason = data.attribution?.reason || data.niche?.reason || data.diversity?.reason

  return (
    <div className="p-6 max-w-7xl">
      {header}

      {/* Executive summary strip */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-2">
        <MetricCard icon={BarChart3} label="Diversity (people)"
          value={byUser.current?.shannon_h?.toFixed(3) ?? '—'}
          sub={byUser.current?.richness
            ? `${byUser.current.richness} people; busiest ran ${pct(byUser.current.dominant_proportion)} of jobs`
            : 'No jobs in this window'}
          warn={byUser.fragility_warning}
          info="Shannon's H': how evenly the window's jobs are spread over the people who ran them, −Σ p·ln p, where p is each person's share of the jobs. 0 when one person ran them all; it grows with more people sharing more evenly (ln of the number of people at most). A cluster whose work rests on one or two people is fragile: its use, and the case for it, change when they leave." />
        <MetricCard icon={Activity} label="Busiest resource"
          value={busiest ? pct(busiest.current_utilization) : '—'}
          color={pressureColor[cap.overall_pressure]}
          sub={busiest ? `${busiest.label}${cap.binding_constraint ? ' — binding' : ''}` : 'Nothing measured'}
          info="Of the CPU cores and memory Slurm has allocated, measured GPU use and the busiest disk, the one closest to full in the latest hour (see Carrying Capacity below). Binding: it is at 75% or more, so it is what would stop more work first." />
        <MetricCard icon={Shield} label="Resilience"
          value={res.resilience_score == null ? '—' : `${res.resilience_score.toFixed(0)}/100`}
          color={res.resilience_score == null ? undefined : res.resilience_score >= 80 ? PAL.green
            : res.resilience_score >= 50 ? PAL.amber : PAL.red}
          sub={res.resilience_score == null ? 'Nothing to read' : `Trend: ${words(res.resilience_trend)}`}
          info="100 minus points for disturbances in the window: 5 per node failure or spike in job failures (up to 30), 15 per one not yet recovered (up to 30), 2 per hour of mean recovery time (up to 20), 10 if recoveries are getting slower; plus 5 if they are getting faster. Drains are listed but not scored: they are usually deliberate." />
        <MetricCard icon={Crosshair} label="Niche overlap"
          value={data.niche?.available === false ? '—' : (data.niche?.high_overlap_pairs?.length || 0)}
          sub={data.niche?.available === false ? 'Not computed' : 'high-overlap pairs'}
          warn={data.niche?.high_overlap_pairs?.length > 0}
          info="Pairs of research groups whose jobs ask for the same mix of resources (cores, memory, GPUs and so on), by Pianka's overlap index (0 to 1); pairs above 0.6 are counted. Groups that want the same things compete for the same nodes." />
        <MetricCard icon={Users} label="Group correlations"
          value={data.externality?.available === false ? '—' : (data.externality?.edges?.length || 0)}
          sub={data.externality?.available === false ? 'Not computed' : 'pairs above threshold'}
          info="Pairs of groups where one group's busy hours (core-hours its jobs held: cores asked for × run time) go together with a higher share of failed jobs in the other's, over the same time windows (Pearson's r of 0.3 or more). A correlation, not proof that one caused the other." />
      </div>

      {groupsOff && groupReason && (
        <div className="flex items-start gap-2 rounded-md border border-border bg-card p-3 mt-4">
          <Info className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />
          <div className="text-sm">
            <span className="font-medium">Group views are off.</span>{' '}
            <span className="text-muted-foreground">{groupReason} Counting a job once for every group
              its owner belongs to made groups that share a busy member look identical, so niche
              overlap and group correlations are not shown.</span>
          </div>
        </div>
      )}

      {/* Detail sections */}
      <DiversitySection data={byUser} />
      <NicheSection data={data.niche} />
      <CapacitySection data={cap} />
      <ResilienceSection data={res} />
      <ExternalitySection data={data.externality} />
    </div>
  )
}

import { useState } from 'react'
import { AlertTriangle, CheckCircle, Info, AlertCircle, Zap, RefreshCw } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { Link, useSearchParams } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { signalGroups, signalKind, findingTitle, QUIET, quietCount } from '@/lib/dashLinks'

// One site at a time, from the hub's combined database. The page says what
// was measured, what wasn't collected here, what stopped updating, and what
// stopped reporting long ago, and never shows "All Clear" unless something
// was measured.

const sevConfig = {
  critical: { color: '#ef4444', bg: '#ef444415', label: 'CRIT', icon: AlertCircle },
  warning:  { color: '#f59e0b', bg: '#f59e0b15', label: 'WARN', icon: AlertTriangle },
  notice:   { color: '#06b6d4', bg: '#06b6d415', label: 'NOTE', icon: Info },
  info:     { color: '#22c55e', bg: '#22c55e15', label: 'INFO', icon: CheckCircle },
}

const healthConfig = {
  good:     { color: '#22c55e', label: 'Good',     desc: 'Nothing notable in what was measured' },
  nominal:  { color: '#06b6d4', label: 'Nominal',  desc: 'Observations, no action needed' },
  degraded: { color: '#f59e0b', label: 'Degraded', desc: 'Action recommended' },
  impaired: { color: '#ef4444', label: 'Impaired', desc: 'Immediate attention needed' },
  unknown:  { color: '#6b7280', label: 'Unknown',  desc: 'Nothing current was measured in this window' },
}

const WINDOWS = [[24, '24 hours'], [72, '3 days'], [168, '7 days'], [720, '30 days']]

const STATUS = {
  measured: { title: 'Measured', dot: 'bg-emerald-500' },
  stale:    { title: 'Not updating', dot: 'bg-amber-400' },
  failed:   { title: 'Could not read', dot: 'bg-red-500' },
  // Silent for over 7 days: a retired collector, listed with its last
  // reading; not read, and not counted against health (nomad 1.7.12).
  stopped:  { title: 'Stopped reporting', dot: 'bg-slate-400' },
  no_data:  { title: 'Nothing to read', dot: 'bg-slate-500' },
}

function SeverityBadge({ severity }) {
  const cfg = sevConfig[severity] || sevConfig.info
  return (
    <span
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[12px] font-bold"
      style={{ background: cfg.bg, color: cfg.color }}
    >
      {cfg.label}
    </span>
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

function Coverage({ coverage }) {
  if (!coverage?.length) return null
  const groups = {}
  for (const c of coverage) (groups[c.status] ||= []).push(c)
  return (
    <div className="rounded-lg border border-border bg-card px-4 py-3 space-y-1.5 text-xs">
      {['measured', 'stale', 'failed', 'stopped', 'no_data'].filter((k) => groups[k]).map((k) => (
        <div key={k} className="flex flex-wrap gap-x-3 gap-y-1">
          <span className="w-28 shrink-0 text-muted-foreground">{STATUS[k].title}</span>
          {groups[k].map((c) => (
            <span key={c.source} className={cn(k === 'stale' && 'text-amber-400', k === 'failed' && 'text-red-400')}
                  title={c.detail || undefined}>
              <span className={cn('inline-block h-1.5 w-1.5 rounded-full mr-1.5 align-middle', STATUS[k].dot)} />
              {c.label}
              {(k === 'stale' || k === 'failed' || k === 'stopped') && c.detail && (
                <span className="text-muted-foreground"> — {c.detail}</span>
              )}
            </span>
          ))}
        </div>
      ))}
    </div>
  )
}

function InsightCard({ insight }) {
  const cfg = sevConfig[insight.severity] || sevConfig.info
  return (
    <div
      className="rounded-lg border border-border bg-card p-4 mb-3"
      style={{ borderLeftWidth: '3px', borderLeftColor: cfg.color }}
    >
      <div className="flex items-center gap-2 mb-2">
        <SeverityBadge severity={insight.severity} />
        <span className="text-sm font-semibold">
          {findingTitle(insight.title)}
        </span>
        <span className="ml-auto text-xs text-muted-foreground">
          {insight.signal_count} signals linked
        </span>
      </div>
      <p className="text-sm text-foreground/90 leading-relaxed mb-2">{insight.narrative}</p>
      {insight.recommendation && (
        <div className="text-xs text-muted-foreground border-t border-border pt-2 mt-2">
          <span className="font-medium">Recommendation:</span> {insight.recommendation}
        </div>
      )}
    </div>
  )
}

function SignalCard({ signal }) {
  const cfg = sevConfig[signal.severity] || sevConfig.info
  const entities = signal.affected_entities || []
  return (
    <div
      className="rounded-lg border border-border bg-card p-3 mb-2"
      style={{ borderLeftWidth: '3px', borderLeftColor: cfg.color }}
    >
      <div className="flex items-center gap-2 mb-1.5">
        <SeverityBadge severity={signal.severity} />
        <span className="text-xs font-medium text-muted-foreground" title={`type: ${signal.type}`}>{signalKind(signal).label}</span>
        {entities.length > 0 && (
          <span className="text-xs text-muted-foreground ml-auto truncate max-w-[50%]" title={entities.join(', ')}>
            {entities.join(', ')}
          </span>
        )}
      </div>
      <p className="text-sm text-foreground/90 leading-relaxed">{signal.narrative}</p>
    </div>
  )
}

// Signals about how things stand now, not how they went (fix 128): a filesystem's
// fill and nodes down are on Now (Alerts) too; here they sit in a box of their own.
const NOW = new Set(['filesystem_usage', 'multiple_nodes_unhealthy'])
const isNow = (s) => NOW.has(s?.title)

function AboutNow({ signals }) {
  if (!signals.length) return null
  return (
    <div className="rounded-lg border border-border bg-card p-4 space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">About now</h2>
        <Link to="/alerts" className="text-xs text-brand-400 hover:underline">Now, at every site</Link>
      </div>
      <p className="text-xs text-muted-foreground">How things stand rather than how they went; Now lists them with the rest.</p>
      <ul className="space-y-1">
        {signals.map((s, i) => (
          <li key={i} className="flex items-start gap-2 text-sm">
            <SeverityBadge severity={s.severity} />
            <span className="text-foreground/90">{s.narrative}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function InsightsPage() {
  // The site and the period in the address (fix 128): an alert's "How it has been doing" opens its site.
  const [params, setParams] = useSearchParams()
  const asked = Number(params.get('hours'))
  const hours = WINDOWS.some(([h]) => h === asked) ? asked : 168
  const site = params.get('site') || null
  const put = (key, value) => {
    const next = new URLSearchParams(params)
    if (value == null) next.delete(key)
    else next.set(key, String(value))
    setParams(next, { replace: true })
  }
  const setHours = (h) => put('hours', h === 168 ? null : h)
  const setSite = (s) => put('site', s)
  // Worst first, then by kind; or a group per kind (fix 53).
  const [by, setBy] = useState('severity')
  // The notices and info under the critical and warning signals: on a click (the page rules).
  const [quiet, setQuiet] = useState(false)
  const query = `/insights/?hours=${hours}${site ? `&site=${encodeURIComponent(site)}` : ''}`
  const { data, loading, error, refetch } = useApi(query)

  const sites = data?.sites || []
  const shownSite = data?.site || site

  const header = (
    <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Zap className="h-6 w-6" style={{ color: '#00BACF' }} />
          Trends
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          How {shownSite ? <span className="text-foreground">{shownSite}</span> : 'this site'} has been doing over the
          period, and where it is heading
          {data?.database?.updated && <> · data as of {data.database.updated}</>}
        </p>
        <p className="text-xs text-muted-foreground mt-0.5">
          What needs attention now, at every site: <Link to="/alerts" className="text-brand-400 hover:underline">Now</Link>.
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
      <div className="max-w-4xl">
        {header}
        <div className="flex items-center justify-center h-64">
          <RefreshCw className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      </div>
    )
  }

  if (error || data?.error) {
    return (
      <div className="max-w-4xl">
        {header}
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-destructive text-sm">
          Could not load insights: {data?.error || error}
        </div>
      </div>
    )
  }

  if (!data) return null

  const health = healthConfig[data.overall_health] || healthConfig.unknown
  const every = data.signals || []
  const now = every.filter(isNow)
  const signals = every.filter((s) => !isNow(s))
  const counts = ['critical', 'warning', 'notice'].map((s) => [s, every.filter((x) => x.severity === s).length])
  const measured = (data.coverage || []).filter((c) => c.status === 'measured').map((c) => c.label.toLowerCase())

  return (
    <div className="max-w-4xl space-y-6">
      {header}

      {/* Health, and what it rests on */}
      <div className="space-y-2">
        <div
          className="rounded-xl border border-border bg-card p-5"
          style={{ borderLeftWidth: '4px', borderLeftColor: health.color }}
        >
          <div className="flex items-center gap-3 mb-1">
            <div
              className="h-3 w-3 rounded-full"
              style={{ background: health.color, boxShadow: `0 0 8px ${health.color}50` }}
            />
            <span className="text-xl font-semibold">Health: {health.label}</span>
          </div>
          <p className="text-sm text-muted-foreground mb-3">{health.desc}</p>
          <div className="flex flex-wrap gap-4 text-sm">
            <span>{signals.length} trend signal{signals.length === 1 ? '' : 's'}{now.length ? `, ${now.length} about now` : ''}</span>
            <span>{data.insight_count} linked findings</span>
            {counts.filter(([, n]) => n).map(([s, n]) => (
              <span key={s} style={{ color: sevConfig[s].color }}>{n} {s}</span>
            ))}
          </div>
        </div>
        <Coverage coverage={data.coverage} />
      </div>
      <AboutNow signals={now} />

      {/* Correlated findings */}
      {data.insights?.length > 0 && (
        <div>
          <h2 className="mb-3 text-lg font-semibold">
            Linked findings
          </h2>
          {data.insights.map((ins, i) => <InsightCard key={i} insight={ins} />)}
        </div>
      )}

      {/* Individual signals */}
      {signals.length > 0 && (
        <div>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">
              Trend signals ({signals.length})
            </h2>
            <Segmented options={[['severity', 'Worst first'], ['kind', 'By kind']]} value={by} onChange={setBy} />
          </div>
          <p className="-mt-1 mb-3 text-xs text-muted-foreground">
            {by === 'severity'
              ? 'Critical first, then warning, notice and info; within each, by what they are about (jobs, storage, nodes, GPUs, ...).'
              : 'Grouped by what they are about, the group with the worst signal first; worst first within each.'}
          </p>
          {signalGroups(signals, by)
            .filter((g) => by !== 'severity' || quiet || !g.signals.every((x) => QUIET.has(x.severity))
              || quietCount(signals) === signals.length)
            .map((g) => (
            <div key={g.label} className="mb-4">
              <h3 className="mb-2 text-xs font-medium text-foreground/80">
                {g.label} <span className="text-muted-foreground">({g.signals.length})</span>
              </h3>
              {g.signals.map((sig, i) => <SignalCard key={i} signal={sig} />)}
            </div>
          ))}
          {by === 'severity' && quietCount(signals) > 0 && quietCount(signals) < signals.length && (
            <button type="button" onClick={() => setQuiet(!quiet)} aria-expanded={quiet}
                    className="text-sm font-medium text-brand-400 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 rounded">
              {quiet ? 'Show only critical and warning' : `Show the other ${quietCount(signals)}: notices and info`}
            </button>
          )}
        </div>
      )}

      {signals.length === 0 && now.length > 0 && (
        <p className="text-sm text-muted-foreground">No trend to note in this period.</p>
      )}
      {every.length === 0 && data.measured && (
        <div className="text-center py-10 text-muted-foreground">
          <CheckCircle className="h-10 w-10 mx-auto mb-3 text-green-500" />
          <p className="text-base font-medium text-foreground">Nothing notable</p>
          <p className="text-sm">In what was measured here: {measured.join(', ')}.</p>
        </div>
      )}

      {every.length === 0 && !data.measured && (
        <div className="text-center py-10 text-muted-foreground">
          <Info className="h-10 w-10 mx-auto mb-3" />
          <p className="text-base font-medium text-foreground">Nothing to assess</p>
          <p className="text-sm">No source had current data for {shownSite || 'this site'} in this window.</p>
        </div>
      )}
    </div>
  )
}

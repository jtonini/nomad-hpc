import { useApi } from '@/hooks/useApi'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  BrainCircuit, Loader2, AlertTriangle, TrendingDown, Clock, Users, Cpu,
  Terminal, CheckCircle2,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { isAdmin } from '@/lib/session'
import { InfoTip } from '@/components/common/InfoTip'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, PieChart, Pie, Cell,
} from 'recharts'

const TOOLTIP_STYLE = {
  backgroundColor: 'hsl(240 10% 6%)',
  border: '1px solid hsl(240 3.7% 15.9%)',
  borderRadius: '0.5rem',
  fontSize: '12px',
  color: '#e2e8f0',
}
const COLORS = ['#ef4444', '#f59e0b', '#f97316', '#e879f9']

// A wait: "0h" under a minute, then minutes, hours, and days past two.
function formatWait(s) {
  if (s == null) return '\u2014'
  if (s < 60) return '0h'
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (s >= 2 * 86400) return `${d}d ${h}h`
  if (s >= 3600) return `${Math.floor(s / 3600)}h ${m}m`
  return `${m}m`
}

function shortDate(t) {
  if (!t) return '\u2014'
  const d = new Date(String(t).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? String(t).slice(0, 10)
    : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

function WaitPatterns({ patterns, idle, days }) {
  const sites = [...new Set(patterns.map((w) => w.site))]
  const idleBySite = {}
  for (const i of idle || []) (idleBySite[i.site] ||= []).push(i)
  return (
    <div className="rounded-lg border border-border bg-card p-4 space-y-4">
      <h3 className="text-sm font-medium flex items-center gap-2">
        <Clock className="h-4 w-4 text-muted-foreground" />
        Waits by Partition
        <span className="text-xs font-normal text-muted-foreground">last {days} days</span>
        <InfoTip label="How the waits are measured">
          From when a job could start to when it started, for every job submitted in the
          last {days} days that has started, including those that started straight away
          ("0h": under a minute). A job waiting for another job to finish, or for a start
          time it was given, could not start yet: that time doesn't count. Jobs Slurm gave
          no such time for (recorded before nomad 1.13) count from submission; each box says
          how many of its jobs count from when they could start. <b>Median</b>: half the jobs
          waited less. <b> 90%</b>: nine jobs in ten started within this. A job on hold
          still counts as waiting. A figure from fewer than 10 jobs is shown faded.
        </InfoTip>
      </h3>
      {sites.map((site) => (
        <div key={site} className="space-y-2">
          {sites.length > 1 && <div className="text-xs font-medium text-muted-foreground">{site}</div>}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {patterns.filter((w) => w.site === site).map((w) => (
              <div key={`${w.site}/${w.partition}`}
                   className={cn('rounded-md border border-border p-3', w.jobs < 10 && 'opacity-60')}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-xs text-muted-foreground uppercase tracking-wider truncate">{w.partition}</span>
                  <span className="text-[10px] text-muted-foreground tabular-nums shrink-0">
                    {w.jobs.toLocaleString()} {w.jobs === 1 ? 'job' : 'jobs'}
                  </span>
                </div>
                <div className="text-[10px] text-muted-foreground mt-1">median wait</div>
                <div className="text-lg font-semibold leading-tight">{formatWait(w.median_wait)}</div>
                <div className="text-[10px] text-muted-foreground">
                  90% within {formatWait(w.p90_wait)} · {w.at_once_share}% in under a minute
                </div>
                {w.from_eligible != null && w.from_eligible < w.jobs && (
                  <div className="text-[10px] text-muted-foreground">
                    {w.from_eligible === 0 ? 'all from submission'
                      : `${w.from_eligible.toLocaleString()} from when they could start`}
                  </div>
                )}
              </div>
            ))}
          </div>
          {idleBySite[site] && (
            <p className="text-[11px] text-muted-foreground">
              No jobs in the last {days} days: {idleBySite[site].map((i) =>
                `${i.partition} (last ${shortDate(i.last_job)})`).join(', ')}
            </p>
          )}
        </div>
      ))}
    </div>
  )
}

function MLPredictionsPanel({ predictions }) {
  const p = predictions
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 rounded-md bg-emerald-500/10 border border-emerald-500/30 px-3 py-2">
        <CheckCircle2 className="h-4 w-4 text-emerald-500" />
        <span className="text-sm text-emerald-400 font-medium">ML model trained — showing real predictions</span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="rounded-md border border-border p-3">
          <div className="text-xs text-muted-foreground">Jobs Analyzed</div>
          <div className="text-lg font-semibold">{p.n_jobs}</div>
        </div>
        <div className="rounded-md border border-border p-3">
          <div className="text-xs text-muted-foreground">Anomalies</div>
          <div className="text-lg font-semibold text-amber-400">{p.n_anomalies}</div>
        </div>
        <div className="rounded-md border border-border p-3">
          <div className="text-xs text-muted-foreground">Threshold</div>
          <div className="text-lg font-semibold">{p.threshold}</div>
        </div>
        <div className="rounded-md border border-border p-3">
          <div className="text-xs text-muted-foreground">Generated</div>
          <div className="text-xs mt-1">{p.created_at ? new Date(p.created_at).toLocaleString() : '\u2014'}</div>
        </div>
      </div>

      {/* High risk jobs */}
      {p.high_risk && p.high_risk.length > 0 && (
        <div className="rounded-lg border border-border bg-card overflow-hidden">
          <div className="px-4 py-2.5 bg-muted/50 text-xs font-medium text-muted-foreground">High Risk Jobs</div>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border">
                <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">Job ID</th>
                <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">User</th>
                <th className="text-right px-4 py-2 text-xs font-medium text-muted-foreground">Risk Score</th>
              </tr>
            </thead>
            <tbody>
              {p.high_risk.slice(0, 20).map((j, i) => (
                <tr key={i} className="border-b border-border last:border-0 hover:bg-muted/30">
                  <td className="px-4 py-2 font-mono text-xs">{j.job_id}</td>
                  <td className="px-4 py-2 text-xs">{j.user_name || j.user}</td>
                  <td className="px-4 py-2 text-right">
                    <span className={cn('text-xs font-medium px-1.5 py-0.5 rounded',
                      j.score > 0.9 ? 'bg-red-500/20 text-red-400' : 'bg-amber-500/20 text-amber-400'
                    )}>
                      {(j.score || j.anomaly_score)?.toFixed(2)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function AnalyticsPanel({ data }) {
  const { failure_rates, failure_types, at_risk_users, wait_patterns, over_provisioned,
          idle_partitions, wait_window_days } = data

  return (
    <div className="space-y-6">
      {/* No model banner */}
      <div className="flex items-center gap-3 rounded-md bg-muted/50 border border-border px-4 py-3">
        <Terminal className="h-5 w-5 text-muted-foreground shrink-0" />
        <div>
          <div className="text-sm font-medium">No ML model trained yet</div>
          <div className="text-xs text-muted-foreground">
            {isAdmin()
              ? <>Run <code className="bg-muted px-1 rounded">nomad train</code> on the hub to generate predictions. Showing analytical patterns below.</>
              : 'Showing analytical patterns below until a model is trained.'}
          </div>
        </div>
      </div>

      {/* Failure Analysis */}
      <div className="grid md:grid-cols-2 gap-4">
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium mb-3 flex items-center gap-2">
            <TrendingDown className="h-4 w-4 text-muted-foreground" />
            Failure Rate by Partition
          </h3>
          <div className="h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={failure_rates} margin={{ left: 8, right: 8, bottom: 8 }}>
                <XAxis dataKey="partition" tick={{ fontSize: 11, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                       height={36} label={{ value: 'partition', position: 'insideBottom', offset: -4, style: { fontSize: 11, fill: '#94a3b8' } }} />
                <YAxis tick={{ fontSize: 11, fill: 'hsl(240 5% 64.9%)' }} axisLine={false} tickLine={false}
                       label={{ value: 'jobs failed (%)', angle: -90, position: 'insideLeft', style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' } }} />
                <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }} />
                <Bar dataKey="failure_rate" fill="#ef4444" radius={[4, 4, 0, 0]} name="Failure %" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium mb-3">Failure Types</h3>
          <div className="h-48">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={(failure_types || []).map(f => ({ name: f.state, value: f.count }))} cx="50%" cy="50%" innerRadius={40} outerRadius={70} paddingAngle={2} dataKey="value">
                  {(failure_types || []).map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                </Pie>
                <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1">
            {(failure_types || []).map((f, i) => (
              <span key={f.state} className="flex items-center gap-1 text-[10px] text-muted-foreground">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: COLORS[i % COLORS.length] }} />
                {f.state} ({f.count})
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Wait patterns */}
      {wait_patterns && wait_patterns.length > 0 && (
        <WaitPatterns patterns={wait_patterns} idle={idle_partitions} days={wait_window_days || 90} />
      )}

      {/* At-risk users */}
      {at_risk_users && at_risk_users.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium mb-3 flex items-center gap-2">
            <Users className="h-4 w-4 text-muted-foreground" />
            Users Needing Support
          </h3>
          <div className="space-y-2">
            {at_risk_users.map((u) => (
              <div key={u.user_name} className="flex items-center justify-between rounded-md border border-border px-4 py-2.5">
                <span className="text-sm font-medium">{u.user_name}</span>
                <div className="flex items-center gap-4 text-xs text-muted-foreground">
                  <span>{u.job_count} jobs</span>
                  <span className="text-amber-400 font-medium">Score: {u.avg_score?.toFixed(1)}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Over-provisioned */}
      {over_provisioned && over_provisioned.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-sm font-medium mb-3 flex items-center gap-2">
            <Cpu className="h-4 w-4 text-muted-foreground" />
            Over-Provisioned Jobs
          </h3>
          <div className="rounded-lg border border-border overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">Job</th>
                  <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">User</th>
                  <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">Cluster</th>
                  <th className="text-left px-4 py-2 text-xs font-medium text-muted-foreground">Started</th>
                  <th className="text-right px-4 py-2 text-xs font-medium text-muted-foreground">Req CPUs</th>
                  <th className="text-right px-4 py-2 text-xs font-medium text-muted-foreground">
                    <span className="inline-flex items-center gap-1">Avg CPU %
                      <InfoTip label="What Avg CPU % means">
                        The CPU time the job used, as a share of what the cores it asked
                        for could have done while it ran: CPU seconds ÷ (run time × cores),
                        from Slurm's accounting. Listed: jobs that asked for more than 4
                        cores and used under 20% of them; the idle cores were held all the
                        same. Caution: nomad reads Slurm's per-task average, so a job that
                        runs many tasks at once (MPI, srun -n) reads lower than it was and
                        can be listed here wrongly.
                      </InfoTip>
                    </span>
                  </th>
                  <th className="text-right px-4 py-2 text-xs font-medium text-muted-foreground">Peak %</th>
                </tr>
              </thead>
              <tbody>
                {over_provisioned.slice(0, 10).map((j) => (
                  <tr key={`${j.site}:${j.job_id}`} className="border-b border-border last:border-0 hover:bg-muted/30">
                    <td className="px-4 py-2 font-mono text-xs">{j.job_name}</td>
                    <td className="px-4 py-2 text-xs">{j.user_name}</td>
                    <td className="px-4 py-2 text-xs">{j.site || '\u2014'}</td>
                    <td className="px-4 py-2 text-xs whitespace-nowrap">{shortDate(j.start_time)}</td>
                    <td className="px-4 py-2 text-right text-xs">{j.req_cpus}</td>
                    <td className="px-4 py-2 text-right text-xs text-amber-400">{j.avg_cpu_percent?.toFixed(1)}%</td>
                    <td className="px-4 py-2 text-right text-xs">{j.peak_cpu_percent?.toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

export function PredictPage() {
  const { data, loading, error } = useApi('/predict/summary')

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading predictions...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }
  if (!data) return null

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <BrainCircuit className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Queue waits</h1>
      </div>

      {data.has_model ? (
        <MLPredictionsPanel predictions={data.predictions} />
      ) : (
        <AnalyticsPanel data={data} />
      )}
    </div>
  )
}

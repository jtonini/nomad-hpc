import { MachineName } from '@/components/common/MachineName'
import { STATE_COLORS, endWord } from '@/lib/jobs'
import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { dashboardRefreshSeconds } from '@/pages/SettingsPage'
import { useApi } from '@/hooks/useApi'
import { useMaintenance } from '@/components/Maintenance'
import { tagText } from '@/lib/maintenance'
import { Score, DIM_NAMES, plural } from '@/components/Scores'
import {
  LayoutDashboard,
  Server,
  Cpu,
  MemoryStick,
  Zap,
  Users,
  AlertTriangle,
  Loader2,
  Cloud,
  GraduationCap,
  ListChecks,
  Clock,
} from 'lucide-react'
import { BusyTimes } from '@/components/BusyTimes'
import {
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
} from 'recharts'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { currentUser, isStaff } from '@/lib/session'
import {
  FAILED, FAILED_KINDS, cloudLink, efficiencyLink, failureSplit, filesystemLink, jobsLink, jobsTitle, nodeLink, nowLink,
  personJobsLink, personJobsTitle, proficiencyLink, roleKind, storageLink, storageTitle,
} from '@/lib/dashLinks'
import { binaryNow } from '@/lib/units'

// The clusters now, and their jobs over a window. Every number says what it
// rests on: "now" comes from each cluster's own latest reading, a cluster
// that has stopped reporting is named instead of averaged in, and job
// figures come from measured jobs only -- nothing unmeasured is a zero.
// Each figure opens its details where the person looking may see them, and
// is plain text where they have no page with more (fix 51, lib/dashLinks).

const LINK = 'rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500'
// A name in a table that opens its details: dotted until hovered, so it
// stands apart from the rows with nowhere to go.
const INLINE = 'underline decoration-dotted decoration-muted-foreground/60 underline-offset-4 hover:text-brand-400 hover:decoration-solid'

const JOB_STATE_COLORS = STATE_COLORS

const TOOLTIP_STYLE = {
  backgroundColor: 'hsl(240 10% 6%)',
  border: '1px solid hsl(240 3.7% 15.9%)',
  borderRadius: '0.5rem',
  fontSize: '12px',
  color: '#e2e8f0',
}

const WINDOWS = [7, 30, 90]

function ago(hours) {
  if (hours == null) return 'at an unknown time'
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min ago`
  if (hours < 48) return `${Math.round(hours)} h ago`
  return `${Math.round(hours / 24)} days ago`
}

function memory(gb) {
  if (gb == null) return '—'
  return gb >= 1024 ? `${(gb / 1024).toFixed(1)} TB` : `${Math.round(gb).toLocaleString()} GB`
}

// Something that happened, however little, is not "0%".
const pct = (v) => (v == null ? '—' : v > 0 && v < 0.5 ? '<1%' : `${Math.round(v)}%`)

function jobsNote(jobs) {
  const parts = [`${jobs.measured.toLocaleString()} measured by NØMAÐ`]
  if (jobs.people > 1 && jobs.busiest_person_percent >= 50) {
    parts.push(`one person ran ${pct(jobs.busiest_person_percent)}`)
  }
  return parts.join(' · ')
}

const personNote = (value, people) =>
  `Median person's typical job: ${pct(value)} (${plural(people, 'person', 'people')})`

const TONE = {
  good: 'text-emerald-400',
  warn: 'text-amber-400',
  bad: 'text-red-400',
}

// A tile with somewhere to go is one link (the whole card, its (i) still its
// own button above it); one without is plain.
function Tile({ label, value, sub, note, icon: Icon, tone, info, to, where }) {
  return (
    <div className={cn('relative rounded-lg border border-border bg-card p-4 flex flex-col gap-1',
      to && 'transition-colors hover:border-brand-400/60 hover:bg-muted/20 focus-within:ring-2 focus-within:ring-brand-500')}>
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider inline-flex items-center gap-1.5">
          {to ? (
            <Link to={to} aria-label={`${label}: open ${where}`} title={`Open ${where}`}
                  className="focus:outline-none after:absolute after:inset-0 after:rounded-lg after:content-['']">
              {label}
            </Link>
          ) : label}
          {info && <InfoTip label={`What "${label}" means`} className="relative z-10">{info}</InfoTip>}
        </span>
        {Icon && <Icon className={cn('h-4 w-4', TONE[tone] || 'text-muted-foreground')} />}
      </div>
      <span className="text-2xl font-semibold tracking-tight tabular-nums">{value}</span>
      {sub && <span className="text-xs text-muted-foreground">{sub}</span>}
      {note && <span className={cn('text-[12px]', TONE[note.tone] || 'text-muted-foreground')}>{note.text}</span>}
      {to && <span aria-hidden="true" className="mt-auto pt-1 text-[12px] text-brand-400">{where} →</span>}
    </div>
  )
}

// Which clusters "now" comes from, and how current each one is. Always
// shown: a total is only as current as its oldest part.
function Freshness({ clusters }) {
  // A cluster in declared maintenance (fix 93) says so, in grey: planned, not an alarm.
  const { bySite: inMaintenance } = useMaintenance()
  if (!clusters?.length) {
    return <p className="text-xs text-muted-foreground">No Slurm cluster has reported node state.</p>
  }
  return (
    <p className="text-xs text-muted-foreground flex flex-wrap gap-x-4 gap-y-1">
      {clusters.map((c) => {
        const m = inMaintenance[c.site]
        const amber = c.stale && !m
        return (
          <span key={c.site} className={amber ? 'text-amber-400' : undefined}>
            <span className={cn('inline-block h-1.5 w-1.5 rounded-full mr-1.5 align-middle',
                                m ? 'bg-muted-foreground' : c.stale ? 'bg-amber-400' : 'bg-emerald-500')} />
            {c.site}: {m ? `${tagText(m, new Date())}; last reading ${ago(c.age_hours)}`
              : c.stale ? `not reporting — last reading ${ago(c.age_hours)}` : `reported ${ago(c.age_hours)}`}
          </span>
        )
      })}
    </p>
  )
}

function nodesTile(nodes, clusters) {
  const reporting = nodes.total - nodes.not_reporting
  const stale = clusters.filter((c) => c.stale)
  const problems = []
  if (nodes.drained) problems.push(`${nodes.drained} drained`)
  if (nodes.down) problems.push(`${nodes.down} down or not responding`)
  return {
    value: `${nodes.up}/${reporting}`,
    sub: problems.length ? problems.join(', ') : reporting ? 'All available' : 'No cluster reporting now',
    note: stale.length
      ? { tone: 'warn', text: `Not counted: ${stale.map((c) => `${plural(c.nodes, 'node')} on ${c.site}`).join(', ')} (not reporting)` }
      : null,
    tone: nodes.down ? 'bad' : nodes.drained || stale.length ? 'warn' : reporting ? 'good' : null,
  }
}

function allocated(percent, cap, clusters) {
  const now = cap.reporting_clusters.length
  if (!now || percent == null) return 'Allocation unknown: no cluster reporting now'
  return `${pct(percent)} allocated now${now < clusters.length ? ` on ${cap.reporting_clusters.join(', ')}` : ''}`
}

function gpuTile(cap) {
  if (!cap.gpus) return { sub: 'No GPUs in node inventory' }
  if (cap.gpu_real_util_percent != null) {
    return {
      sub: `${pct(cap.gpu_real_util_percent)} busy now (DCGM, ${plural(cap.gpu_measured, 'GPU')})`,
      note: cap.gpu_measured < cap.gpus
        ? { text: `${cap.gpus - cap.gpu_measured} without a DCGM reading` } : null,
    }
  }
  return {
    sub: 'Use not measured',
    note: {
      text: cap.gpu_sources?.includes('nvidia-smi')
        ? 'nvidia-smi only says a kernel ran, not how busy the GPU was; needs DCGM'
        : 'No recent GPU readings',
    },
  }
}

function UnavailableNodes({ nodes, staff }) {
  if (!nodes.unavailable?.length) return null
  return (
    <details className="rounded-lg border border-border bg-card px-4 py-3" open={nodes.unavailable_total <= 5}>
      <summary className="cursor-pointer text-sm">
        {plural(nodes.unavailable_total, 'node')} unavailable now
        {nodes.unavailable_total > nodes.unavailable.length &&
          <span className="text-xs text-muted-foreground"> (first {nodes.unavailable.length} shown)</span>}
        <Link to={nowLink('unavailable')} className={cn('ml-3 text-xs text-brand-400 hover:underline', LINK)}>
          Show them on Nodes
        </Link>
      </summary>
      {/* In a box of its own: on a phone it scrolls inside it (index.css), and
          the reason wraps, rather than the page sliding sideways. */}
      <div>
      <table className="mt-3 w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th className="text-left font-medium py-1 pr-4">Node</th>
            <th className="text-left font-medium py-1 pr-4">Cluster</th>
            <th className={cn('text-left font-medium py-1', staff && 'pr-4')}>State</th>
            {/* Slurm's reason is staff's: an admin's free text can name people (the route leaves it out). */}
            {staff && <th className="text-left font-medium py-1">Reason</th>}
          </tr>
        </thead>
        <tbody>
          {nodes.unavailable.map((u) => (
            <tr key={`${u.site}/${u.node}`} className="border-t border-border">
              <td className="py-1.5 pr-4 font-medium">
                <Link to={nodeLink(u)} title={staff ? `Open ${u.node}: its jobs, history and disks` : `Show ${u.node} on Nodes`}
                      className={cn(INLINE, LINK)}>{u.node}</Link>
              </td>
              <td className="py-1.5 pr-4 text-muted-foreground">{u.site}</td>
              <td className={cn('py-1.5', staff && 'pr-4', u.condition === 'down' ? 'text-red-400' : 'text-amber-400')}>{u.state}</td>
              {staff && <td className="py-1.5 text-muted-foreground min-w-[10rem]" style={{ whiteSpace: 'normal' }}>{u.reason || '—'}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </details>
  )
}

// ── Storage ──
function bytes(n) {
  if (n == null) return '—'
  // the person's units (fix 136, lib/units.js): TB unless they chose TiB
  const k = binaryNow() ? 1024 : 1000
  const [T, G, M] = binaryNow() ? ['TiB', 'GiB', 'MiB'] : ['TB', 'GB', 'MB']
  const tb = n / k ** 4
  if (tb >= 1) return `${tb >= 100 ? Math.round(tb) : tb.toFixed(1)} ${T}`
  if (n >= k ** 3) return `${Math.round(n / k ** 3)} ${G}`
  return `${Math.round(n / k ** 2)} ${M}`
}

// The thresholds nomad alerts on by default: warning at 80%, critical at 95%.
const fullness = (p) => (p == null ? null : p >= 95 ? 'bad' : p >= 80 ? 'warn' : 'good')
const BAR = { good: 'bg-emerald-500', warn: 'bg-amber-500', bad: 'bg-red-500' }

function growth(s) {
  if (s.growth_bytes_per_day == null) return { text: 'too little history', muted: true }
  const month = s.growth_bytes_per_day * 30
  if (Math.abs(month) < 0.001 * s.total_bytes) return { text: 'steady', muted: true }
  return { text: `${month > 0 ? '+' : '−'}${bytes(Math.abs(month))} / 30 days` }
}

function fullIn(s) {
  if (s.growth_bytes_per_day == null) return { text: '—' }
  if (s.days_until_full != null) {
    const d = s.days_until_full
    return {
      text: d < 60 ? `~${d} days` : `~${Math.round(d / 30)} months`,
      tone: d < 30 ? 'bad' : d < 90 ? 'warn' : null,
    }
  }
  if (s.full_beyond_horizon) return { text: 'over 2 years' }
  return { text: 'not filling' }
}

// One box per machine. Mounts on a machine that report the same size and
// the same use are one pool of space (a cluster whose /home and /scratch are
// one volume): one row, one bar and one forecast for both, since filling one
// fills the other. A filesystem that another site also mounts says so.
function byMachine(storage) {
  const sites = {}
  for (const s of storage) (sites[s.site || '\u2014'] ||= []).push(s)
  return Object.entries(sites).map(([site, rows]) => {
    const taken = new Set()
    const pools = []
    for (const r of rows) {
      if (taken.has(r.path)) continue
      const twins = rows.filter((o) => o !== r && !taken.has(o.path)
        && (r.same_as || []).some((x) => x.site === r.site && x.path === o.path))
      for (const t of [r, ...twins]) taken.add(t.path)
      pools.push({
        ...r,
        paths: [r.path, ...twins.map((t) => t.path)].sort(),
        elsewhere: (r.same_as || []).filter((x) => x.site !== r.site),
      })
    }
    pools.sort((a, b) => (b.used_percent ?? 0) - (a.used_percent ?? 0))
    const total = pools.reduce((n, p) => n + (p.total_bytes || 0), 0)
    return { site, pools, total, worst: pools[0]?.used_percent ?? 0 }
  }).sort((a, b) => b.worst - a.worst)
}

function Storage({ storage, links }) {
  if (!storage?.length) return null
  const machines = byMachine(storage)
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">Storage</h2>
      <div className="rounded-lg border border-border bg-card overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              <th className="text-left font-medium px-4 py-2">Filesystem</th>
              <th className="text-right font-medium px-4 py-2">Size</th>
              <th className="text-left font-medium px-4 py-2 w-1/4">Used</th>
              <th className="text-right font-medium px-4 py-2">Growth</th>
              <th className="text-right font-medium px-4 py-2">Full in</th>
            </tr>
          </thead>
          {machines.map((m) => (
            <tbody key={m.site} className="border-b border-border last:border-0">
              <tr className="bg-muted/40">
                <th colSpan={5} className="text-left px-4 py-1.5 font-semibold">
                  <MachineName name={m.site} />
                  <span className="ml-2 font-normal text-muted-foreground">
                    {m.pools.length} {m.pools.length === 1 ? 'filesystem' : 'filesystems'} · {bytes(m.total)}
                  </span>
                </th>
              </tr>
              {m.pools.map((s) => {
                const tone = fullness(s.used_percent)
                const g = growth(s)
                const f = fullIn(s)
                return (
                  <tr key={`${s.site}:${s.path}`} className="border-t border-border/60">
                    <td className="px-4 py-2 pl-6">
                      {(() => {
                        // Who holds the space where nomad-storage.sh reads it
                        // (fix 51); otherwise, for staff, how full it has been
                        // day by day (fix 53: a machine's own disks).
                        const space = storageLink(s, links)
                        const to = space || filesystemLink(s, links.role)
                        return to ? (
                          <Link to={to} title={space ? storageTitle(s, to) : `How full ${s.path} on ${s.site} has been, day by day`}
                                className={cn('font-medium font-mono', INLINE, LINK)}>
                            {s.paths.join(' + ')}
                          </Link>
                        ) : <span className="font-medium font-mono">{s.paths.join(' + ')}</span>
                      })()}
                      {s.stale && <span className="ml-2 text-amber-400">last reading {ago(s.age_hours)}</span>}
                      {s.paths.length > 1 && (
                        <div className="text-[12px] text-muted-foreground">
                          one pool: same size and same use, so they share their space
                        </div>
                      )}
                      {s.elsewhere.length > 0 && (
                        <div className="text-[12px] text-muted-foreground">
                          looks like {s.elsewhere.map((o) => `${o.path} on ${o.site}`).join(', ')}: probably the same filesystem
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">{bytes(s.total_bytes)}</td>
                    <td className="px-4 py-2">
                      <div className="flex items-center gap-2">
                        <div className="h-2 flex-1 rounded-full bg-muted overflow-hidden">
                          <div className={cn('h-full rounded-full', BAR[tone] || 'bg-muted')}
                               style={{ width: `${Math.min(100, s.used_percent ?? 0)}%` }} />
                        </div>
                        <span className={cn('w-10 text-right tabular-nums', TONE[tone])}>{pct(s.used_percent)}</span>
                      </div>
                      <div className="mt-0.5 text-[12px] text-muted-foreground">{bytes(s.available_bytes)} free</div>
                    </td>
                    <td className={cn('px-4 py-2 text-right tabular-nums', g.muted && 'text-muted-foreground')}>{g.text}</td>
                    <td className={cn('px-4 py-2 text-right tabular-nums', TONE[f.tone])}>{f.text}</td>
                  </tr>
                )
              })}
            </tbody>
          ))}
        </table>
      </div>
      <p className="text-[12px] text-muted-foreground">
        Growth and "full in" follow the trend of the last 30 days' daily averages; a filesystem that fills in bursts can fill sooner.
        Colours follow nomad's alert thresholds (80% warning, 95% critical).
      </p>
    </section>
  )
}

function JobStateChart({ jobsByState, days, role }) {
  const data = Object.entries(jobsByState || {}).map(([state, count]) => ({ name: state, value: count }))
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <h3 className="text-sm font-medium mb-3">How jobs ended, last {days} days</h3>
      {data.length === 0 ? (
        <p className="h-48 flex items-center justify-center text-sm text-muted-foreground">No jobs finished in this period.</p>
      ) : (
        <>
          <div className="h-48">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={data} cx="50%" cy="50%" innerRadius={45} outerRadius={75} paddingAngle={2} dataKey="value">
                  {data.map((entry) => (
                    <Cell key={entry.name} fill={JOB_STATE_COLORS[entry.name] || '#6b7280'} />
                  ))}
                </Pie>
                <Tooltip contentStyle={TOOLTIP_STYLE} itemStyle={{ color: '#e2e8f0' }} labelStyle={{ color: '#e2e8f0' }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1">
            {data.map((d) => (
              <Link key={d.name} to={jobsLink({ states: [d.name], days })} title={jobsTitle(role, endWord(d.name))}
                    className={cn('flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline', LINK)}>
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: JOB_STATE_COLORS[d.name] || '#6b7280' }} />
                {endWord(d.name)} ({d.value.toLocaleString()})
              </Link>
            ))}
          </div>
          {data.some((d) => FAILED.includes(d.name)) && (
            <Link to={jobsLink({ states: FAILED, days })} title={jobsTitle(role, 'Failed or hit a limit')}
                  className={cn('mt-2 inline-block text-xs text-brand-400 hover:underline', LINK)}>
              {role === 'staff' ? 'Every job' : role === 'pi' ? "Your lab's jobs" : 'Your jobs'} that failed or hit a time or memory limit →
            </Link>
          )}
        </>
      )}
    </div>
  )
}

// What each kind of failure is, said once for the column (fix 52).
const FAILED_INFO = (
  <>
    <p>Jobs that ended in the period without finishing, by how they ended:</p>
    <ul className="mt-1 space-y-0.5">
      {FAILED_KINDS.map((k) => (
        <li key={k.state}><span className="font-medium">{k.label}</span> ({k.state}): {k.help}.</li>
      ))}
    </ul>
    <p className="mt-1">The percentage is of the person's jobs in the period. A cancelled job is not counted. Each number opens those jobs on Explain.</p>
  </>
)

const ENDED = Object.fromEntries(FAILED_KINDS.map((k) => [k.state, k.ended]))

// One person's failures: the count, then which way, each opening those jobs
// where the person looking may see them (lib/dashLinks).
function FailedCell({ u, days, role, me }) {
  if (!u.failed) return <span className="text-muted-foreground">—</span>
  const open = (states) => personJobsLink({ person: u.user_name, states, days }, { role, me })
  const all = open(FAILED)
  const count = `${u.failed.toLocaleString()} (${pct((100 * u.failed) / u.job_count)})`
  const split = failureSplit(u.failed_by)
  // Amber from one job in five; below that, plain (the page rules: colour
  // where something needs a look, not on every row).
  const tone = u.failed / u.job_count >= 0.2 ? 'text-amber-400' : 'text-foreground'
  return (
    <>
      {all ? (
        <Link to={all} title={personJobsTitle(u.user_name, 'failed or hit a limit')}
              className={cn(tone, INLINE, LINK)}>{count}</Link>
      ) : <span className={tone}>{count}</span>}
      {split.length > 0 && (
        // On a phone the column's figures don't wrap (index.css), but this
        // line may, between kinds, so the table still fits the screen.
        <span className="mt-0.5 block whitespace-normal text-xs leading-snug text-muted-foreground">
          {split.map((k, i) => {
            const to = open([k.state])
            const text = `${k.count.toLocaleString()} ${k.label}`
            return (
              <Fragment key={k.state}>
                {i > 0 && ' '}
                <span className="whitespace-nowrap">
                  {to ? (
                    <Link to={to} title={personJobsTitle(u.user_name, ENDED[k.state])}
                          className={cn(INLINE, LINK)}>{text}</Link>
                  ) : text}
                  {i < split.length - 1 && ' ·'}
                </span>
              </Fragment>
            )
          })}
        </span>
      )}
    </>
  )
}

function TopUsers({ users, finished, days, role }) {
  if (!users || users.length === 0) return null
  const me = currentUser()?.username
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <h3 className="text-sm font-medium mb-3 flex items-center gap-2">
        <Users className="h-4 w-4 text-muted-foreground" />
        Most jobs, last {days} days
      </h3>
      <table className="w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th className="text-left font-medium py-1">Person</th>
            <th className="text-right font-medium py-1 pl-2">Jobs</th>
            <th className="text-right font-medium py-1 pl-2">Share</th>
            <th className="text-right font-medium py-1">
              <span className="inline-flex items-center justify-end gap-1">
                Failed or hit a limit
                <InfoTip label={'What "Failed or hit a limit" counts'}>{FAILED_INFO}</InfoTip>
              </span>
            </th>
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.user_name} className="border-t border-border">
              <td className="py-1.5 align-top">
                <Link to={`/edu/trajectory?user=${encodeURIComponent(u.user_name)}`}
                      className="font-medium hover:text-brand-400">{u.user_name}</Link>
              </td>
              <td className="py-1.5 pl-2 text-right align-top tabular-nums">{u.job_count.toLocaleString()}</td>
              <td className="py-1.5 pl-2 text-right align-top tabular-nums text-muted-foreground">
                {finished ? pct((100 * u.job_count) / finished) : '—'}
              </td>
              <td className="py-1.5 pl-2 text-right align-top tabular-nums">
                <FailedCell u={u} days={days} role={role} me={me} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// How long jobs waited to start on each cluster (fix 122): with Now and When
// it's busiest, Overview's answer for those who aren't staff to "is it a
// good time to submit?". The figures are Systems and busy times' own.
const waitWords = (h) => (h == null ? '—' : h * 60 < 60 ? `${Math.max(1, Math.round(h * 60))} min`
  : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`)

function Waiting({ infra }) {
  const clusters = (infra?.sources || []).filter((x) => x.kind === 'cluster' && x.metrics)
  if (!clusters.length) return null
  const days = infra.cluster_days ?? 30
  return (
    <section className="space-y-3">
      <h2 className="flex items-center gap-1 text-lg font-semibold">
        Waiting to start
        <InfoTip label="What the wait is">
          From when a job could start to when it did, for the jobs submitted on each cluster in the last {days} days
          that have started: half waited less than this. Time spent waiting for another job to finish, or for a start
          time the job was given, doesn&apos;t count. A job that asks for less (cores, memory, time) usually waits less.
        </InfoTip>
      </h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {clusters.map((x) => (
          <div key={x.name} className={cn('rounded-lg border bg-card p-4', x.flag === 'high_wait' ? 'border-amber-500/40' : 'border-border')}>
            <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{x.name}</div>
            <div className={cn('mt-1 text-2xl font-semibold', x.flag === 'high_wait' && 'text-amber-400')}>
              {waitWords(x.metrics.median_wait_hours)}
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              {x.metrics.started_jobs
                ? `the median wait of ${plural(x.metrics.started_jobs, 'job')} started in the last ${days} days`
                : `no jobs started in the last ${days} days`}
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

export function DashboardPage() {
  const [days, setDays] = useState(30)
  const refresh = dashboardRefreshSeconds()
  const { data, loading, error } = useApi(`/dashboard/summary?days=${days}`, { refreshInterval: refresh * 1000 })
  // Who is looking decides where each figure leads (fix 51): staff see the
  // whole installation; a PI their labs; anyone else their own.
  const staff = isStaff()
  const scope = useApi(staff ? null : '/diagnostics/scope', { enabled: !staff })
  const role = roleKind({ staff, labs: scope.data?.labs })
  const withSpace = (data?.storage || []).some((s) => s.space)
  const whole = useApi(role === 'pi' && withSpace ? '/diagnostics/storage-use/servers' : null,
                       { enabled: role === 'pi' && withSpace })
  const labUse = useApi(role === 'pi' && withSpace ? '/storage/lab?days=30' : null,
                        { enabled: role === 'pi' && withSpace })
  const mine = useApi(!staff && withSpace ? '/storage/me?days=30' : null, { enabled: !staff && withSpace })
  // For everyone but staff (fix 122): how long jobs wait, beside Now.
  const infra = useApi(staff ? null : '/infrastructure/', { enabled: !staff })
  const at = (p) => `${p.server}:${p.path}`
  const links = {
    role,
    whole: new Set((whole.data?.servers || []).map((s) => s.server)),
    lab: new Set((labUse.data?.people || []).flatMap((m) => (m.paths || []).map(at))),
    mine: new Set((mine.data?.me?.paths || []).map(at)),
  }

  if (!data && loading) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin mr-2" />
        Loading dashboard...
      </div>
    )
  }
  if (!data || data.detail || !data.nodes) {
    return (
      <div className="flex items-center justify-center h-64 text-destructive">
        <AlertTriangle className="h-5 w-5 mr-2" />
        Failed to load dashboard: {data?.detail || error || 'unexpected response'}
      </div>
    )
  }

  const { nodes, clusters, capacity: cap, jobs, efficiency: eff, proficiency: prof, top_users, cloud } = data
  const nt = nodesTile(nodes, clusters)
  const gt = gpuTile(cap)

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center gap-3">
        <LayoutDashboard className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Overview</h1>
        <span className="ml-auto text-xs text-muted-foreground flex items-center gap-1.5">
          {error ? (
            <><AlertTriangle className="h-3.5 w-3.5 text-amber-400" /> Couldn't refresh ({error}); showing the last reading</>
          ) : (
            <><span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" /> Auto-refresh {refresh}s</>
          )}
        </span>
      </div>

      {/* Now */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Now</h2>
        <Freshness clusters={clusters} />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <Tile label="Nodes available" value={nt.value} sub={nt.sub} note={nt.note} icon={Server} tone={nt.tone}
                to={nowLink('nodes')} where="Nodes"
                info="Compute nodes Slurm reports able to take jobs (not down or drained), out of every node of the clusters on this page, at each cluster's last reading. A cluster that has not reported recently is counted as not reporting, not as up." />
          <Tile label="CPU cores" value={cap.cpus.toLocaleString()}
                sub={allocated(cap.cpus_allocated_percent, cap, clusters)} icon={Cpu}
                to={nowLink('cpu')} where="Nodes, busiest cores first"
                info="Every core Slurm has on these nodes. Allocated: the share that running jobs hold right now, as Slurm assigns them. Held is not the same as busy: a job can hold 32 cores and use 2 (see CPU: core-hours used, below)." />
          <Tile label="Memory" value={memory(cap.memory_gb)}
                sub={allocated(cap.memory_allocated_percent, cap, clusters)} icon={MemoryStick}
                to={nowLink('memory')} where="Nodes, most memory given first"
                info="RAM on the compute nodes, as Slurm counts it for jobs (each node's RealMemory), added up. Allocated: the share running jobs asked for and hold right now, not what they use." />
          <Tile label="GPUs" value={cap.gpus.toLocaleString()} sub={gt.sub} note={gt.note} icon={Zap}
                to={cap.gpus ? nowLink('gpu') : null} where="the GPU nodes"
                info="GPUs on the compute nodes, from Slurm's GRES. Busy: how hard the GPUs are working, from NVIDIA's DCGM, averaged over the GPUs with a reading in the last 2 hours. nvidia-smi's utilization is not used: it says only that some kernel ran, however little of the GPU it used." />
        </div>
        <UnavailableNodes nodes={nodes} staff={staff} />
      </section>

      <Storage storage={data.storage} links={links} />

      {/* For everyone but staff (fix 122): is it a good time to submit? How long
          jobs wait, and when the clusters are busiest; the cloud's cost and the
          window's figures across everyone's jobs are staff's. */}
      {!staff && <Waiting infra={infra.data} />}
      {!staff && <BusyTimes role={role} />}

      {staff && cloud && (
        <div className="rounded-lg border border-border bg-card p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Cloud className="h-5 w-5 text-brand-500" />
            <div>
              <span className="text-sm font-medium">{cloud.n_instances} cloud instances</span>
              <span className="text-xs text-muted-foreground ml-3">Avg CPU: {cloud.avg_cpu_util}%</span>
            </div>
          </div>
          <div className="flex items-center gap-4">
            <span className="text-sm font-medium">${Number(cloud.total_cost_7d || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} <span className="text-xs text-muted-foreground">in the last 7 days</span></span>
            {cloudLink(role) && <Link to={cloudLink(role)} className={cn('text-xs text-brand-400 hover:underline', LINK)}>View Cloud →</Link>}
          </div>
        </div>
      )}

      {/* The window */}
      {staff && <section className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold">Jobs that finished in the last {data.days} days</h2>
          <div className="flex rounded-md border border-border overflow-hidden text-xs">
            {WINDOWS.map((d) => (
              <button key={d} onClick={() => setDays(d)}
                      className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', d === days ? 'bg-brand-500/20 text-foreground font-medium' : 'text-muted-foreground hover:text-foreground')}>
                {d} days
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <Tile label="Jobs finished" value={jobs.finished.toLocaleString()}
                sub={jobs.finished ? `${pct(jobs.failed_percent)} failed or hit a time or memory limit` : 'None in this period'}
                note={jobs.finished ? { text: jobsNote(jobs) } : null}
                icon={ListChecks}
                to={jobs.finished ? jobsLink({ days: data.days }) : null}
                where={role === 'staff' ? 'the jobs, on Explain' : role === 'pi' ? "your lab's jobs, on Explain" : 'your jobs, on Explain'}
                info="Slurm jobs that ended in the period, whatever their outcome. Failed: ended FAILED, TIMEOUT, OUT_OF_MEMORY or NODE_FAIL (a cancelled job is not counted as failed)." />
          {/* Weighted by size and length: what jobs were given, and how much
              of it they used. A median over jobs would describe whoever ran
              the most jobs; the median person is beside it. */}
          <Tile label="CPU: core-hours used" value={pct(eff.cpu_core_hours_percent)}
                sub={eff.cpu_jobs ? `of the core-hours ${plural(eff.cpu_jobs, 'measured job')} requested` : 'No CPU measurements in this period'}
                note={eff.cpu_person_median_percent != null ? { text: personNote(eff.cpu_person_median_percent, eff.cpu_people) } : null}
                icon={Cpu}
                to={eff.cpu_jobs ? efficiencyLink() : null} where={role === 'staff' ? 'Recommendations' : 'your recommendations'}
                info="Of all the core-hours the measured jobs asked for (cores × run time), the share they used, from Slurm's accounting of CPU time. Big, long jobs weigh more. Below it, the median person: each person's median job, then the median over people, so one busy person cannot set the figure. Jobs that run many tasks at once (MPI) read low: nomad takes Slurm's per-task average." />
          <Tile label="Memory: used at peak" value={pct(eff.memory_hours_percent)}
                sub={eff.memory_jobs
                  ? `of the memory requested, by memory-hours (${plural(eff.memory_jobs, 'job')})${eff.memory_impossible ? `; ${eff.memory_impossible.toLocaleString()} readings larger than any node left out` : ''}`
                  : 'No memory measurements in this period'}
                note={eff.memory_person_median_percent != null ? { text: personNote(eff.memory_person_median_percent, eff.memory_people) } : null}
                icon={MemoryStick}
                to={eff.memory_jobs ? efficiencyLink() : null} where={role === 'staff' ? 'Recommendations' : 'your recommendations'}
                info="Each job's peak memory against the memory it asked for, weighted by how long it held it (memory-hours). A job needs room for its peak, so a figure well under 100% means memory was reserved and never used. Readings larger than any node at the site are Slurm counting shared memory once per process; they are left out and counted." />
          <Tile label="Proficiency, median person"
                value={prof?.median != null ? <Score value={prof.median} /> : '—'}
                sub={prof?.people
                  ? `across ${plural(prof.people, 'person', 'people')}${prof.p25 != null ? ` · middle half ${Math.round(prof.p25)}–${Math.round(prof.p75)}` : ''}`
                  : prof?.error ? `Couldn't score jobs: ${prof.error}`
                  : prof ? 'No measured jobs to score' : 'Needs nomad 1.7.5 where the Console runs'}
                note={prof?.common_issue
                  ? { text: `Most common to work on: ${DIM_NAMES[prof.common_issue.dimension] || prof.common_issue.dimension} (${prof.common_issue.people} of ${prof.people})` }
                  : null}
                icon={GraduationCap}
                to={prof?.people ? proficiencyLink(role) : null} where={role === 'staff' ? 'People over time' : 'your Trajectory'}
                info="Each person's score over their measured jobs that finished in the period: CPU, memory, time, I/O and GPU each scored 0–100 per job, averaged per measure, then averaged together. The tile is the median person; the middle half is the 25th to 75th percentile. The same scores as on People over time and in Groups' reports." />
        </div>
        <div className="grid md:grid-cols-2 gap-4">
          <JobStateChart jobsByState={jobs.by_state} days={data.days} role={role} />
          <TopUsers users={top_users} finished={jobs.finished} days={data.days} role={role} />
        </div>
      </section>}
    </div>
  )
}

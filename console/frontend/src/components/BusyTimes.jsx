// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// When each machine is busiest (fix 45): nomad.facts.busy through
// /api/infrastructure/busy -- the most in use at once and when, a typical
// week by weekday and hour, the busiest and quietest hours.
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Loader2, CalendarClock, ChevronRight } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { useTheme } from '@/hooks/useTheme'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { busyLink, busyLinkWords } from '@/lib/dashLinks'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const WINDOWS = [30, 90]

const num = (v, digits = 0) =>
  v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits })

function when(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short',
                                       hour: '2-digit', minute: '2-digit' })
}

// How often a node read above its CPUs: a share, or a count when rare.
function overCores(load) {
  const n = load.over_cores_readings || 0
  if (!n) return ''
  return load.over_cores_pct >= 0.1
    ? `; a node above its CPUs in ${num(load.over_cores_pct, 1)}% of readings`
    : `; a node above its CPUs in ${n} reading${n === 1 ? '' : 's'}`
}

// At the highest load, nodes above their CPUs: storage that stalled, or
// more threads than CPUs -- so the peak doesn't read as CPUs in use.
function stallText(peak) {
  const n = peak?.nodes_above_cores || 0
  return n ? `${n} node${n === 1 ? '' : 's'} above ${n === 1 ? 'its' : 'their'} CPUs then; ` : ''
}

function peakText(p, unit = '') {
  if (!p) return 'not measured'
  return `${num(p.value, 1)}${p.of != null ? ` of ${num(p.of, 1)}` : ''}${unit}` +
    (p.pct != null ? ` (${num(p.pct, 0)}%)` : '')
}

// What can be drawn for each kind of machine, and its peaks.
function measures(m) {
  if (m.kind === 'cluster') {
    const e = m.entry
    return [
      { key: 'cores', label: 'CPUs allocated', grid: e.week.cores_allocated_pct, unit: '%' },
      { key: 'load', label: 'Load', grid: e.week.load_pct, unit: '%' },
      e.week.memory_allocated_pct && { key: 'mem', label: 'Memory allocated', grid: e.week.memory_allocated_pct, unit: '%' },
      { key: 'held', label: 'Memory held', grid: e.week.memory_held_pct, unit: '%' },
    ].filter((x) => x && x.grid && x.grid.flat().some((v) => v != null))
  }
  if (m.kind === 'interactive') {
    const e = m.entry
    return [
      { key: 'people', label: 'People on', grid: e.week.people, unit: '' },
      e.week.computing && { key: 'computing', label: 'Computing', grid: e.week.computing, unit: '' },
      e.machine && { key: 'cpu', label: 'Machine CPU', grid: e.machine.week.busy_pct, unit: '%' },
    ].filter(Boolean)
  }
  const e = m.entry
  return [
    e.week.busy_cores_pct && { key: 'busy', label: 'CPUs busy', grid: e.week.busy_cores_pct, unit: '%' },
    e.week.machines_busy && { key: 'machines', label: 'Machines busy', grid: e.week.machines_busy, unit: '' },
  ].filter(Boolean)
}

function peaks(m) {
  const e = m.entry
  if (m.kind === 'cluster') {
    const mem = e.memory.allocated
    return [
      { label: 'Most CPUs allocated at once', value: peakText(e.cores.allocated.peak, ' CPUs'),
        at: e.cores.allocated.peak?.at, sub: `${num(e.cores.allocated.mean_pct)}% on average` },
      { label: 'Most load', value: peakText(e.cores.load.peak),
        at: e.cores.load.peak?.at,
        sub: stallText(e.cores.load.peak) + `${num(e.cores.load.mean_pct)}% of CPUs on average` + overCores(e.cores.load),
        help: "Load counts threads ready to run as well as running, and processes waiting on storage, so it is not CPUs in use. Each node's counts up to its CPUs; a node whose storage stalls can read far above them, and how often a node read above its CPUs is said apart. Where Slurm holds jobs to the CPUs they asked for (task/cgroup), that means jobs started more threads than CPUs they asked for, or were waiting on storage." },
      mem.tracked === false
        ? { label: 'Memory allocated', value: 'Not tracked',
            sub: "Slurm here doesn't count memory as a resource (SelectTypeParameters without _Memory)" }
        : { label: 'Most memory allocated at once', value: peakText(mem.peak, ' GB'), at: mem.peak?.at,
            sub: `${num(mem.mean_pct)}% on average` },
      e.memory.held && {
        label: 'Most memory held', value: peakText(e.memory.held.peak, ' GB'), at: e.memory.held.peak?.at,
        sub: `${num(e.memory.held.mean_pct)}% on average; jobs used this or less`,
        help: "On the nodes running jobs, each node's memory less what Slurm reports free, out of the memory of all the nodes in service. Slurm's free memory is the kernel's, which counts the file cache as used, so this is the most the jobs could have used, not what they used. Nodes running nothing count as none." },
    ].filter(Boolean)
  }
  if (m.kind === 'interactive') {
    return [
      { label: 'Most people on at once', value: num(e.people.peak?.value), at: e.people.peak?.at,
        sub: `${num(e.people.mean, 1)} on average` },
      e.computing && { label: 'Most computing at once', value: num(e.computing.peak?.value), at: e.computing.peak?.at,
        sub: `${num(e.computing.mean, 1)} on average`,
        help: 'People whose notebook kernel or RStudio session was busy in the hour.' },
      e.session_memory_gb && { label: 'Most memory held by sessions', value: `${num(e.session_memory_gb.peak?.value, 1)} GB`,
        at: e.session_memory_gb.peak?.at },
      e.machine && { label: "Machine's busiest", value: peakText(e.machine.busy_cores.peak, ' CPUs'),
        at: e.machine.busy_cores.peak?.at, sub: `${num(e.machine.busy_cores.mean_pct)}% busy on average`,
        help: "The server's own CPU (mpstat), everything on it included. mpstat counts each hardware thread as a CPU: a server whose cores run two threads each has twice as many CPUs as cores, and with every core busy it can read as about half busy." },
    ].filter(Boolean)
  }
  return [
    e.busy_cores
      ? { label: 'Most CPUs busy at once', value: peakText(e.busy_cores.peak, ' CPUs'), at: e.busy_cores.peak?.at,
          sub: `${num(e.busy_cores.mean_pct)}% on average`,
          help: "The CPUs people's sessions kept busy, from each person's CPU counters (the machines' own services not included); all the group's machines together, in ten-minute averages. A CPU is a hardware thread: two per core on machines with hyperthreading." }
      : { label: 'CPUs busy', value: 'Not measured', sub: 'no per-person CPU readings from these machines' },
    e.memory_in_use && { label: 'Most memory in use', value: peakText(e.memory_in_use.peak, ' GB'),
      at: e.memory_in_use.peak?.at },
    e.machines_busy && { label: 'Most machines busy at once', value: peakText(e.machines_busy.peak), at: e.machines_busy.peak?.at,
      sub: 'busy: a CPU or more in use' },
  ].filter(Boolean)
}

function WeekGrid({ grid, label, unit }) {
  const [cell, setCell] = useState(null)
  // The busier the hour, the stronger its square's colour: brighter on the
  // dark theme, darker on the light one, so the legend names the one shown.
  const { theme } = useTheme()
  const strongest = theme === 'light' ? 'Darkest' : 'Brightest'
  const known = grid.flat().filter((v) => v != null)
  const top = Math.max(0, ...known)
  if (!known.length) return <p className="text-sm text-muted-foreground">Nothing recorded in this window.</p>
  if (!top) return <p className="text-sm text-muted-foreground">None at any hour in this window.</p>
  const say = (d, h) => {
    const v = grid[d][h]
    return `${WEEKDAYS[d]} ${String(h).padStart(2, '0')}:00–${String(h + 1).padStart(2, '0')}:00: ` +
      (v == null ? 'not recorded' : `${num(v, 1)}${unit} ${label.toLowerCase()}, on average`)
  }
  // HTML, not a drawing scaled to fit: the labels stay readable on a phone.
  return (
    <div className="max-w-xl">
      <div className="flex items-stretch gap-1">
      <div className="text-[12px] text-muted-foreground [writing-mode:vertical-rl] rotate-180 text-center self-center">day</div>
      <div className="flex-1 min-w-0">
      <div className="grid gap-[2px]" style={{ gridTemplateColumns: '2.25rem repeat(24, minmax(0, 1fr))' }}
           role="img" aria-label={`${label}, on average, by weekday and hour`}>
        <div />
        {Array.from({ length: 24 }, (_, h) => (
          <div key={h} className="text-[12px] leading-3 text-muted-foreground">{h % 6 === 0 ? `${h}:00` : ''}</div>
        ))}
        {grid.map((row, d) => [
          <div key={`l${d}`} className="pr-1.5 text-right text-[12px] leading-none text-muted-foreground self-center">{WEEKDAYS[d]}</div>,
          ...row.map((v, h) => (
            <button key={`${d}-${h}`} type="button" title={say(d, h)} onClick={() => setCell([d, h])}
                    aria-label={say(d, h)}
                    className={cn('aspect-square rounded-[3px]',
                      v ? 'bg-brand-600 dark:bg-brand-400'
                        : v === 0 ? 'bg-zinc-200 dark:bg-zinc-800'
                          : 'border border-dashed border-zinc-300 dark:border-zinc-700',
                      cell && cell[0] === d && cell[1] === h && 'ring-1 ring-foreground')}
                    style={v ? { opacity: 0.12 + 0.88 * (v / top) } : undefined} />
          )),
        ])}
      </div>
      <div className="pl-9 text-center text-[12px] text-muted-foreground">hour of the day</div>
      </div>
      </div>
      <p className="mt-1.5 text-xs text-muted-foreground min-h-[1rem]">
        {cell ? say(cell[0], cell[1]) : `${strongest} = ${num(top, 1)}${unit}; dashed = not recorded. Tap an hour for its figure.`}
      </p>
    </div>
  )
}

function hoursText(cells, unit) {
  return (cells || []).map((c) => `${c.weekday} ${String(c.hour).padStart(2, '0')}:00 (${num(c.value, 0)}${unit})`).join(' · ') || '—'
}

function Each({ rows }) {
  if (!rows?.length) return null
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-muted-foreground">
          <tr>
            <th className="text-left font-medium pb-1 pr-3">Machine</th>
            <th className="text-right font-medium pb-1 pr-3">CPUs</th>
            <th className="text-right font-medium pb-1 pr-3">Memory</th>
            <th className="text-right font-medium pb-1 pr-3">
              <span className="inline-flex items-center gap-1">Busy on average
                <InfoTip label="Why some machines are not measured">
                  From each person's CPU counters on the machine. "No readings": none came from it in this
                  window, because nobody was logged on, or because the machine can't be read that way (it needs
                  cgroup v2 user slices and python3, and the collector must reach it).
                </InfoTip>
              </span>
            </th>
            <th className="text-left font-medium pb-1 pr-3">Most CPUs busy</th>
            <th className="text-left font-medium pb-1">Most memory in use</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name} className="border-t border-border/50">
              <td className="py-1 pr-3 font-mono">{r.name}</td>
              <td className="py-1 pr-3 text-right">{r.cores}</td>
              <td className="py-1 pr-3 text-right">{r.memory_gb == null ? '—' : `${num(r.memory_gb)} GB`}</td>
              <td className="py-1 pr-3 text-right">{r.cpu_measured ? `${num(r.mean_busy_pct)}%` : 'no readings'}</td>
              <td className="py-1 pr-3">{r.peak_cores ? `${num(r.peak_cores.value, 1)}, ${when(r.peak_cores.at)}` : '—'}</td>
              <td className="py-1">{r.peak_memory_gb ? `${num(r.peak_memory_gb.value, 1)} GB, ${when(r.peak_memory_gb.at)}` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const KIND = { cluster: 'cluster', interactive: 'interactive server', workstations: 'workstations' }

export function BusyTimes({ role } = {}) {
  const [days, setDays] = useState(30)
  const { data, loading, error } = useApi(`/infrastructure/busy?days=${days}`)
  const machines = useMemo(() => {
    if (!data?.available) return []
    return [
      ...(data.clusters || []).map((e) => ({ kind: 'cluster', key: `c:${e.site}`, label: e.site, entry: e })),
      ...(data.interactive || []).map((e) => ({
        kind: 'interactive', key: `i:${e.site}:${e.server}`, entry: e,
        label: e.server && e.server !== 'local' ? `${e.site} / ${e.server}` : e.site })),
      // A lab's workstations (fix 46: by lab), or a site's in no lab (staff).
      ...(data.workstations || []).map((e) => ({ kind: 'workstations', key: `w:${e.lab || 'site:' + e.site}`,
        label: e.lab ? (e.label || e.lab) : `${e.site}: no lab`, entry: e })),
    ]
  }, [data])
  const [pick, setPick] = useState(null)
  const [measure, setMeasure] = useState(null)
  const m = machines.find((x) => x.key === pick) || machines[0]
  const to = m ? busyLink(m, role) : null
  const ms = m ? measures(m) : []
  const shown = ms.find((x) => x.key === measure) || ms[0]

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <CalendarClock className="h-5 w-5 text-brand-500" />
          <h2 className="text-lg font-semibold">When it's busiest</h2>
          <InfoTip label="What these figures are">
            Each cluster, interactive server and group of workstations over the last {days} days: the most
            in use at once and when, a typical week (each weekday's hour averaged over the window), and its
            busiest and quietest hours. CPUs allocated is what Slurm handed out; load and memory held are what
            the nodes report. A CPU is what each system counts as one: Slurm's CPUs on the clusters (cores, on
            nodes that run one thread per core), and a hardware thread on servers and workstations (two per core
            with hyperthreading). Times are each site's local time.
          </InfoTip>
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

      {loading && !data && (
        <div className="flex items-center text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin mr-2" /> Working it out...</div>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data && !data.available && <p className="text-sm text-muted-foreground">{data.why}</p>}
      {data?.available && !machines.length && !data.clusters_all_out?.length && (
        <p className="text-sm text-muted-foreground">Nothing measured in the last {days} days.</p>
      )}
      {data?.available && (data.clusters_all_out || []).map((c) => (
        <p key={c.site} className="text-sm text-muted-foreground">
          <span className="font-mono">{c.site}</span>: every node out of service in the last {days} days
          ({num(c.readings)} readings, {when(c.from)} to {when(c.until)}).
        </p>
      ))}

      {m && (
        <div className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-4">
          <div className="flex flex-wrap gap-1.5">
            {machines.map((x) => (
              <button key={x.key} onClick={() => { setPick(x.key); setMeasure(null) }}
                      className={cn('rounded-md border px-3 py-2 sm:py-1 text-xs font-mono',
                        x.key === m.key ? 'border-brand-500 bg-brand-500/15 text-foreground'
                          : 'border-border text-muted-foreground hover:text-foreground')}>
                {x.label}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">
            {m.kind === 'workstations'
              ? (m.entry.lab ? 'lab workstations' : `workstations in no lab, collected by ${m.entry.site}`)
              : KIND[m.kind]}
            {m.kind === 'cluster' ? `, ${m.entry.nodes} nodes in service` +
              (m.entry.nodes_out?.most
                ? ` (out of service: ${m.entry.nodes_out.mean < 0.05 ? '<0.1' : num(m.entry.nodes_out.mean, 1)} on average, at most ${m.entry.nodes_out.most}; left out of the totals)`
                : '') +
              (m.entry.every_minutes != null ? (m.entry.every_minutes < 1 ? ', read more than once a minute'
                : `, read about every ${num(m.entry.every_minutes)} min`) : '') : ''}
            {m.kind === 'workstations' ? `, ${m.entry.machines} machine${m.entry.machines === 1 ? '' : 's'}, ${num(m.entry.cores)} CPUs` : ''}
            {' '}· since {when(m.entry.from)}
            {m.entry.stopped && <span className="text-amber-400"> · readings stopped {when(m.entry.until)}</span>}
            {to && (
              <>
                {' '}·{' '}
                <Link to={to} className="inline-flex items-center gap-0.5 text-brand-400 hover:underline">
                  {busyLinkWords(m, to)}<ChevronRight className="h-3 w-3" />
                </Link>
              </>
            )}
          </p>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 sm:gap-3">
            {peaks(m).map((p) => (
              <div key={p.label} className="rounded-md border border-border bg-muted/20 p-2.5 sm:p-3">
                <div className="flex items-center gap-1 text-xs text-muted-foreground">
                  {p.label}{p.help && <InfoTip label={`What "${p.label}" means`}>{p.help}</InfoTip>}
                </div>
                <div className="mt-1 text-sm sm:text-base font-semibold">{p.value}</div>
                {p.at && <div className="text-xs text-muted-foreground">{when(p.at)}</div>}
                {p.sub && <div className="text-xs text-muted-foreground">{p.sub}</div>}
              </div>
            ))}
          </div>

          {shown && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">A typical week</span>
                {ms.length > 1 && (
                  <div className="flex flex-wrap rounded-md border border-border overflow-hidden text-xs">
                    {ms.map((x) => (
                      <button key={x.key} onClick={() => setMeasure(x.key)}
                              className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', x.key === shown.key
                                ? 'bg-brand-500/20 text-foreground font-medium' : 'text-muted-foreground hover:text-foreground')}>
                        {x.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <WeekGrid grid={shown.grid} label={shown.label} unit={shown.unit} />
            </div>
          )}

          {m.entry.busiest?.length ? (
            <div className="text-sm space-y-1">
              <div><span className="text-muted-foreground">Busiest:</span> {hoursText(m.entry.busiest, m.kind === 'interactive' ? '' : '%')}</div>
              <div><span className="text-muted-foreground">Quietest:</span> {hoursText(m.entry.quietest, m.kind === 'interactive' ? '' : '%')}</div>
              <div className="text-xs text-muted-foreground">
                ranked by {m.kind === 'cluster' ? 'CPUs allocated' : m.kind === 'interactive' ? 'people on' : 'CPUs busy'}, on average
              </div>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              No busiest or quietest hours: each hour of the week needs readings on two days or more, and they must differ.
            </p>
          )}

          {m.kind === 'workstations' && data.machines_listed && <Each rows={m.entry.each} />}
        </div>
      )}
    </section>
  )
}

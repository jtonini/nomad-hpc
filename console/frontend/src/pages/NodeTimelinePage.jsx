// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// A node's timeline (fix 101): /nodes/timeline?site=&node=, over the last
// 6 hours to 30 days, or ?from= &to=. Its cores, load, memory, GPUs,
// temperatures, clock and local disk, one chart each, all moving together:
// the cursor on one shows the same moment on every one, with what happened
// then (Grafana's shared crosshair). Marked on every chart: when it was
// drained or down, maintenance, gaps in the readings, jobs starting and
// ending, out-of-memory kills, power events and alerts; the same in a table
// below, the accessible way to read them. nomad's own answer (nomad facts
// node), so a link to it, the command line and the local AI agree.
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { ArrowLeft, Loader2, AlertTriangle, Link2, Check } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { here } from '@/lib/base'
import {
  RANGES, KINDS, LINE, JOB_LINES_MOST, windowOf, query, rows, ticksFor, shownGroups, marks, counts, tick, when,
  value, said, localIso, ms, startsLate,
} from '@/lib/timeline'

const SYNC = 'node-timeline'
const CONDITION = {
  up: ['in service', 'text-emerald-400'], draining: ['draining', 'text-amber-400'],
  drained: ['drained', 'text-red-400'], down: ['down', 'text-red-400'],
}

function Readout({ active, payload, label, info, unit, moments, spans, stepMs }) {
  if (!active || label == null) return null
  const near = spans.filter((s) => s.x1 <= label && label <= s.x2)
    .concat(moments.filter((m) => Math.abs(m.x - label) <= stepMs / 2))
  return (
    <div className="rounded-md border border-border bg-popover px-3 py-2 text-xs shadow-md max-w-xs">
      <div className="font-medium">{when(label)}</div>
      {(payload || []).map((p) => (
        <div key={p.dataKey} className="flex justify-between gap-4">
          <span className="text-muted-foreground">{info[p.dataKey]?.label || p.dataKey}</span>
          <span>{value(p.value, unit)}</span>
        </div>
      ))}
      {near.slice(0, 4).map((m, i) => (
        <div key={i} className="mt-1 flex items-start gap-1.5">
          <span className="mt-1 h-2 w-2 shrink-0 rounded-full" style={{ background: m.colour }} aria-hidden="true" />
          <span>{m.text}</span>
        </div>
      ))}
      {near.length > 4 && <div className="mt-1 text-muted-foreground">and {near.length - 4} more</div>}
    </div>
  )
}

function Chart({ group, data, win, info, shown, focus, step, last }) {
  const spanHours = (win.to - win.from) / 3600000
  const ticks = useMemo(() => ticksFor(win.from, win.to), [win.from, win.to])
  const unit = group.unit
  const yDomain = unit === '°C'
    ? [(lo) => Math.floor((lo - 5) / 5) * 5, (hi) => Math.ceil((hi + 5) / 5) * 5]
    : [0, (hi) => Math.max(100, Math.ceil(hi / 25) * 25)]
  const critical = group.id === 'temperature' ? info.temp_c?.critical : null
  // Programs' memory read only from partway through the window (fix 123): from when.
  const late = group.keys.includes('mem_used_pct') ? startsLate(data.series?.mem_used_pct, win.from, step * 60000) : null
  return (
    <section aria-labelledby={`chart-${group.id}`} className="rounded-lg border border-border bg-card p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2 px-1">
        <h2 id={`chart-${group.id}`} className="text-sm font-medium">{group.title}</h2>
        <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
          {group.keys.map((k) => (
            <span key={k} className="inline-flex items-center gap-1.5">
              <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" stroke={LINE[k].colour}
                strokeWidth="2.5" strokeDasharray={LINE[k].dash} strokeOpacity={LINE[k].opacity ?? 1} /></svg>
              {info[k]?.label}
              {k === 'disk_used_pct' && info[k]?.paths?.length ? ` (${info[k].paths.join(', ')})` : ''}
            </span>
          ))}
        </div>
      </div>
      {/* Why a line isn't drawn, as nomad says it (fix 112, nomad 1.45.1: memory Slurm doesn't allocate) */}
      {group.keys.map((k) => info[k]?.note).filter(Boolean).map((n) => (
        <p key={n} className="px-1 pt-0.5 text-xs text-muted-foreground">{n}</p>
      ))}
      {late && (
        <p className="px-1 pt-0.5 text-xs text-muted-foreground">
          Memory in use by programs is read from {when(late)}: nomad reads it from each node since 1.47.1, and has
          no reading of it before then. Slurm&apos;s own figure counts the file cache as used, so it isn&apos;t drawn in its place.
        </p>
      )}
      <p className="sr-only">{group.keys.map((k) => said(data.series[k], info[k]?.label, unit)).join('. ')}.</p>
      <div className="h-[150px]" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data.rows} syncId={SYNC} syncMethod="value" margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="#334155" strokeDasharray="3 3" vertical={false} />
            <XAxis type="number" dataKey="t" domain={[win.from, win.to]} scale="time" allowDataOverflow
                   ticks={ticks} tickFormatter={(t) => tick(t, spanHours)} tick={{ fontSize: 12, fill: '#94a3b8' }}
                   height={last ? 22 : 16} interval={0} />
            <YAxis domain={yDomain} width={44} tick={{ fontSize: 12, fill: '#94a3b8' }} allowDataOverflow
                   tickFormatter={(v) => (unit === '°C' ? `${v}°` : `${v}%`)} />
            {shown.spans.map((s, i) => (
              <ReferenceArea key={`s${i}`} x1={s.x1} x2={s.x2} fill={s.colour} fillOpacity={s.kind === 'gap' ? 0.08 : 0.14}
                             stroke="none" ifOverflow="hidden" />
            ))}
            {critical && <ReferenceLine y={critical} stroke="#ef4444" strokeDasharray="4 4" ifOverflow="hidden" />}
            {shown.moments.map((m, i) => (
              <ReferenceLine key={`m${i}`} x={m.x} stroke={m.colour} strokeOpacity={0.7} ifOverflow="hidden" />
            ))}
            {focus != null && <ReferenceLine x={focus} stroke="#f8fafc" strokeWidth={2} ifOverflow="hidden" />}
            <Tooltip isAnimationActive={false} cursor={{ stroke: '#cbd5e1', strokeWidth: 1 }}
                     content={<Readout info={info} unit={unit} moments={shown.moments} spans={shown.spans}
                                       stepMs={step * 60000} />} />
            {group.keys.map((k) => (
              <Line key={k} dataKey={k} type="linear" stroke={LINE[k].colour} strokeWidth={2} strokeDasharray={LINE[k].dash}
                    strokeOpacity={LINE[k].opacity ?? 1}
                    dot={false} isAnimationActive={false} connectNulls={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  )
}

function Range({ win, site, node, setParams }) {
  const [from, setFrom] = useState(localIso(win.from))
  const [to, setTo] = useState(localIso(win.to))
  const [copied, setCopied] = useState(false)
  const pick = (id) => setParams({ site, node, range: id })
  const apply = (e) => {
    e.preventDefault()
    if (ms(from) != null && ms(to) != null && ms(to) > ms(from)) setParams({ site, node, from, to })
  }
  // A link to this very window (not "the last 24 hours" of whoever opens it).
  const copy = async () => {
    const url = `${window.location.origin}${here('/nodes/timeline')}?${new URLSearchParams({ site, node, from: localIso(win.from), to: localIso(win.to) })}`
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { window.prompt('The link to this window:', url) }
  }
  return (
    <div className="flex flex-wrap items-end gap-3">
      <div role="group" aria-label="Time window" className="flex flex-wrap gap-1">
        {RANGES.map((r) => (
          <button key={r.id} type="button" onClick={() => pick(r.id)} aria-pressed={win.range === r.id}
                  className={cn('rounded-md border px-2.5 py-1 text-xs',
                    win.range === r.id ? 'border-brand-500 bg-brand-500/15 text-foreground' : 'border-border text-muted-foreground hover:text-foreground')}>
            {r.label}
          </button>
        ))}
      </div>
      <form onSubmit={apply} className="flex flex-wrap items-end gap-2 text-xs">
        <label className="flex flex-col gap-0.5 text-muted-foreground">From
          <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)}
                 className="rounded-md border border-border bg-background px-2 py-1 text-foreground" />
        </label>
        <label className="flex flex-col gap-0.5 text-muted-foreground">To
          <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)}
                 className="rounded-md border border-border bg-background px-2 py-1 text-foreground" />
        </label>
        <button type="submit" className="rounded-md border border-border px-2.5 py-1 hover:bg-accent">Show</button>
      </form>
      <button type="button" onClick={copy} className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">
        {copied ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Link2 className="h-3.5 w-3.5" aria-hidden="true" />}
        {copied ? 'Link copied' : 'Copy a link to this window'}
      </button>
    </div>
  )
}

export function NodeTimelinePage() {
  const [params, setParams] = useSearchParams()
  const site = params.get('site') || ''
  const node = params.get('node') || ''
  const win = useMemo(() => windowOf(params), [params])
  const url = site && node ? `/v1/node?${query(site, node, win)}` : null
  const { data, loading, error } = useApi(url, { refreshInterval: win.range ? 60_000 : undefined })
  const [on, setOn] = useState({})
  const [focus, setFocus] = useState(null)

  const merged = useMemo(() => ({ rows: rows(data?.series, (data?.window?.step_minutes || 5) * 60000),
                                   series: data?.series || {} }), [data])
  const groups = useMemo(() => shownGroups(data), [data])
  const tally = useMemo(() => counts(data?.events), [data])
  const tooManyJobs = (tally.job || 0) > JOB_LINES_MOST
  const shown = useMemo(() => marks(data?.events, { ...on, job: tooManyJobs ? false : on.job }), [data, on, tooManyJobs])
  const listed = (data?.events || []).filter((e) => on[e.kind] !== false)

  if (!site || !node) {
    return <p className="text-sm text-muted-foreground">Open a node from <Link to="/nodes" className="underline">Nodes</Link>.</p>
  }
  const back = `/nodes?cluster=${encodeURIComponent(site)}&node=${encodeURIComponent(node)}`
  const n = data?.node
  const [state, tone] = CONDITION[n?.condition] || [n?.condition, 'text-muted-foreground']
  const others = data?.jobs?.others
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to={back} className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> Nodes
          </Link>
          <h1 className="mt-1 text-xl font-semibold">{node} <span className="text-muted-foreground font-normal">on {site}</span></h1>
          {n && (
            <p className="text-sm text-muted-foreground">
              {[n.note, `${n.cpus} cores`, `${n.memory_gb} GB`, n.gpus ? `${n.gpus} GPUs` : null, n.partitions || null]
                .filter(Boolean).join(' · ')}
              {' · '}<span className={tone}>{state}</span>
              {n.reason && <span> ({n.reason})</span>}
            </p>
          )}
        </div>
      </div>
      <Range key={`${win.from}-${win.to}`} win={win} site={site} node={node} setParams={setParams} />

      {loading && !data && (
        <div className="flex items-center gap-2 py-8 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Loading…</div>
      )}
      {error && !data && (
        <p role="alert" className="flex items-center gap-2 text-sm text-red-400"><AlertTriangle className="h-4 w-4" />{error}</p>
      )}
      {data && (
        <>
          <ul className="space-y-0.5 text-sm">
            {data.summary.slice(1).map((s) => <li key={s}>{s}</li>)}
          </ul>
          <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            <legend className="sr-only">Marked on the charts</legend>
            <span className="text-muted-foreground">Marked:</span>
            {Object.entries(KINDS).filter(([k]) => tally[k]).map(([k, kind]) => (
              <label key={k} className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={on[k] !== false} onChange={(e) => setOn({ ...on, [k]: e.target.checked })} />
                <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: kind.colour }} aria-hidden="true" />
                {kind.label} ({tally[k]})
              </label>
            ))}
            {tooManyJobs && <span className="text-muted-foreground">Jobs: too many to draw ({tally.job}); they are in the table.</span>}
          </fieldset>
          <p className="text-xs text-muted-foreground">
            Move the cursor over any chart: every chart shows the same moment, with what happened then.
            {data.window.step_minutes > 5 && ` Each point is ${data.window.step_minutes} minutes (temperatures: the highest).`}
          </p>
          <div className="space-y-3">
            {groups.map((g, i) => (
              <Chart key={g.id} group={g} data={merged} win={win} info={data.series_info} shown={shown} focus={focus}
                     step={data.window.step_minutes} last={i === groups.length - 1} />
            ))}
            {!groups.length && <p className="text-sm text-muted-foreground">No readings of this node in this window.</p>}
          </div>

          <section aria-labelledby="node-events" className="rounded-lg border border-border bg-card">
            <h2 id="node-events" className="px-4 pt-3 text-sm font-medium">What happened</h2>
            {data.scope === 'person' && others && (others.started || others.ended) ? (
              <p className="px-4 pt-1 text-xs text-muted-foreground">
                Your own jobs are listed; others' are counted: {others.started} started and {others.ended} ended.
              </p>
            ) : null}
            {listed.length ? (
              <table className="mt-2 w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th scope="col" className="px-4 py-1.5 text-left font-normal">When</th>
                    <th scope="col" className="px-4 py-1.5 text-left font-normal">What</th>
                    <th scope="col" className="px-4 py-1.5 text-left font-normal">Details</th>
                  </tr>
                </thead>
                <tbody>
                  {listed.map((e, i) => (
                    <tr key={i} className={cn('border-b border-border last:border-0 align-top', focus === ms(e.at) && 'bg-accent/40')}>
                      <td className="px-4 py-1.5 whitespace-nowrap">
                        <button type="button" className="underline-offset-2 hover:underline" onClick={() => setFocus(ms(e.at))}
                                aria-label={`Show ${when(e.at)} on the charts`}>
                          {when(e.at)}{e.until ? ` to ${when(e.until)}` : ''}
                        </button>
                      </td>
                      <td className="px-4 py-1.5 whitespace-nowrap">
                        <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: KINDS[e.kind]?.colour }} aria-hidden="true" />
                        {KINDS[e.kind]?.label || e.kind}
                      </td>
                      <td className="px-4 py-1.5">{e.text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="px-4 py-3 text-sm text-muted-foreground">Nothing marked in this window.</p>}
          </section>
        </>
      )}
    </div>
  )
}

export default NodeTimelinePage

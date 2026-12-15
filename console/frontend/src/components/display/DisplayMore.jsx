// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The corridor display, touched (fix 103): what opens when a curious person
// touches a node, a partition, a day of the week, a card of Getting better,
// or "What is a cluster made of?". Each says what it is in words a passer-by reads,
// with the day's data drawn; each has its own Back, and the screen returns
// to the tour on its own when no one has touched it for a while. The node's
// and the partition's come from /api/display/more, by the display's rules
// (no person, job or node reason; counts only where enough people make them).
import { useEffect, useState } from 'react'
import { COLOURS as C, grouped, waitWords } from '@/lib/display'
import { PartView } from '@/components/display/PartsMore'
import {
  EXPLAIN, at, comparedWords, dayName, hourPoints, jobWords, nodeLabel, nodeNowWords, nodeTitle, partitionNow,
  partitionTitle, partitionWeek, smooth, spanText, specWords, timeChart, warmWords, workWords,
} from '@/lib/displayMore'

const HOURLY_GAP = 2 * 3600000    // hour-by-hour figures: a line from one hour to the next

export function BackButton({ children, onClick }) {
  return (
    <button type="button" onClick={onClick} data-control className="nd-square"
            style={{ fontSize: 26, padding: '12px 26px', minHeight: 60, display: 'flex', alignItems: 'center', gap: 10, flex: 'none' }}>
      <svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
           strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>
      {children}
    </button>
  )
}

// What /api/display/more says of ``params`` (null: nothing asked).
function useMore(fetchMore, params) {
  const [state, setState] = useState({ data: null, error: null })
  const key = params ? JSON.stringify(params) : ''
  useEffect(() => {
    if (!params) return undefined
    let stop = false
    setState({ data: null, error: null })
    fetchMore(params).then((data) => { if (!stop) setState({ data, error: null }) })
      .catch((e) => { if (!stop) setState({ data: null, error: e.message || 'not read' }) })
    return () => { stop = true }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  return state
}

// A chart over a span of time: a line and its area, hour ticks, and bands where
// the thing wasn't computing. ``series``: [{points, colour, label}].
export function TimeChart({ series, since, until, top, spans, width = 800, height = 190, unit = '%', label, gapMs }) {
  const box = { x0: 70, x1: width - 10, y0: height - 38, y1: 10 }
  const charts = series.map((s) => ({ ...s, c: timeChart(s.points, box, { since, until, top, spans, gapMs }) }))
  const first = charts[0]?.c
  if (!first?.y) return null
  const max = first.top
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${width} ${height}`} width="100%" height={height} style={{ display: 'block' }}>
      {first.bands.map((b) => (
        <rect key={b.x} x={b.x} y={box.y1} width={Math.max(2, b.w)} height={box.y0 - box.y1}
              fill="url(#nd-hatch)" stroke={C.outline} strokeDasharray="6 6" />
      ))}
      <defs>
        <pattern id="nd-hatch" width="12" height="12" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="12" stroke={C.line} strokeWidth="6" />
        </pattern>
      </defs>
      <g stroke={C.line} strokeWidth="1">
        {[max, max / 2, 0].map((v) => <line key={v} x1={box.x0} x2={box.x1} y1={first.y(v)} y2={first.y(v)} />)}
      </g>
      <g fill={C.muted} fontSize="22" fontFamily="Inter, sans-serif" textAnchor="end">
        {[max, max / 2, 0].map((v) => <text key={v} x={box.x0 - 10} y={first.y(v) + 8}>{grouped(v)}{unit}</text>)}
      </g>
      {charts.map((s) => (
        <g key={s.label}>
          {s.fill !== false && <path d={s.c.area} fill={s.colour} fillOpacity="0.2" />}
          <path d={s.c.line} fill="none" stroke={s.colour} strokeWidth="3" strokeLinejoin="round"
                strokeDasharray={s.dashed ? '10 8' : undefined} />
        </g>
      ))}
      <g fill={C.soft} fontSize="22" fontFamily="Inter, sans-serif" textAnchor="middle">
        {first.ticks.map((t) => <text key={t.x} x={t.x} y={height - 6}>{t.text}</text>)}
      </g>
    </svg>
  )
}

function Lines({ lines }) {
  return (
    <ul style={{ margin: 0, padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8, fontSize: 24, lineHeight: 1.3 }}>
      {lines.filter(Boolean).map((l) => (
        <li key={l} style={{ display: 'grid', gridTemplateColumns: '20px minmax(0, 1fr)', gap: 12 }}>
          <span aria-hidden="true" style={{ width: 10, height: 10, borderRadius: '50%', background: C.accent, marginTop: 11 }} />
          <span>{l}</span>
        </li>
      ))}
    </ul>
  )
}

function Waiting({ error, what }) {
  return (
    <p style={{ margin: 0, fontSize: 28, color: C.muted }} role="status">
      {error ? `This ${what} can't be read just now.` : `Reading this ${what}'s day…`}
    </p>
  )
}

function Panel({ title, sub, onBack, back, children }) {
  return (
    <section className="nd-card nd-scene" aria-label={title}
             style={{ padding: '26px 34px', display: 'flex', flexDirection: 'column', gap: 14, minHeight: 0, alignSelf: 'stretch', overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 24 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 0 }}>
          <h2 className="nd-serif" style={{ margin: 0, fontSize: 38, lineHeight: 1.1 }}>{title}</h2>
          {sub && <p style={{ margin: 0, fontSize: 24, color: C.muted }}>{sub}</p>}
        </div>
        <BackButton onClick={onBack}>{back}</BackButton>
      </div>
      {children}
    </section>
  )
}

// ── A node ──

export function NodePanel({ site, i, fetchMore, onBack }) {
  const { data: d, error } = useMore(fetchMore, { what: 'node', site: site.name, i, n: site.nodes.total })
  const title = d ? nodeTitle(d) : 'A node'
  const sub = d ? `${site.name}, ${nodeLabel(d)} · ${specWords(d)}` : `${site.name}, node ${i + 1} of ${site.nodes.total}`
  if (!d) return <Panel title={title} sub={sub} onBack={onBack} back="The cluster"><Waiting error={error} what="node" /></Panel>
  const series = [{ points: d.series.cpu_alloc_pct || [], colour: C.live, label: 'cores running jobs' }]
  if (d.series.gpu_busy_pct) {
    series.push({ points: smooth(d.series.gpu_busy_pct, 30), colour: C.accent, label: 'GPUs busy (half-hour averages)', fill: false, dashed: true })
  }
  const lines = [workWords(d), jobWords(d.jobs), ...d.spans.map((s) => `${spanText(s)}.`), warmWords(d)]
  if (d.partitions?.length) lines.push(`Jobs reach it through ${d.partitions.join(' and ')}.`)
  return (
    <Panel title={title} sub={sub} onBack={onBack} back="The cluster">
      <p style={{ margin: 0, fontSize: 30, color: d.now?.out ? C.long : C.text }}>{nodeNowWords(d)}</p>
      <figure style={{ margin: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
        <figcaption style={{ fontSize: 24, color: C.muted, display: 'flex', gap: 24, flexWrap: 'wrap' }}>
          <span>The last 24 hours:</span>
          {series.map((s) => (
            <span key={s.label} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, color: C.soft }}>
              <span aria-hidden="true" style={{ width: 28, height: 0, borderTop: `4px ${s.dashed ? 'dashed' : 'solid'} ${s.colour}` }} />
              {s.label}
            </span>
          ))}
          {d.spans.length > 0 && <span style={{ color: C.soft }}>▨ not computing</span>}
        </figcaption>
        <TimeChart series={series} since={d.window.since} until={d.window.until} top={100} spans={d.spans}
                   label={`${nodeTitle(d)} over the last 24 hours. ${workWords(d)}`} />
      </figure>
      <Lines lines={lines} />
    </Panel>
  )
}

// ── A partition ──

export function PartitionPanel({ site, row, fetchMore, onBack }) {
  const params = row.kind === 'labs' ? { what: 'partition', site: site.name, labs: true }
    : { what: 'partition', site: site.name, name: row.name }
  const { data: d, error } = useMore(fetchMore, params)
  const title = d ? partitionTitle(d) : (row.kind === 'labs' ? 'Lab nodes' : row.name)
  if (!d) return <Panel title={title} sub={site.name} onBack={onBack} back="The cluster"><Waiting error={error} what="partition" /></Panel>
  const since = d.hours[0]?.hour
  const until = d.hours[d.hours.length - 1]?.hour
  return (
    <Panel title={title} sub={`${site.name} · ${partitionNow(d)}`} onBack={onBack} back="The cluster">
      <p style={{ margin: 0, fontSize: 24, color: C.muted }}>
        {d.labs != null
          ? 'Nodes a lab bought for its own work, kept here with the rest: its people\'s jobs come first.'
          : `A partition is a line jobs join: these nodes run the jobs that ask for "${d.name}".`}
      </p>
      <figure style={{ margin: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
        <figcaption style={{ fontSize: 24, color: C.muted }}>Cores running jobs, hour by hour, the last 24 hours</figcaption>
        <TimeChart series={[{ points: hourPoints(d.hours), colour: C.live, label: 'cores' }]} since={since} until={until}
                   top={d.cores || undefined} unit="" gapMs={HOURLY_GAP} label={`Cores running jobs in ${title}, hour by hour, the last 24 hours.`} />
      </figure>
      <Lines lines={partitionWeek(d)} />
    </Panel>
  )
}

// ── A day of the week ──

export function DayView({ day, onBack }) {
  const since = day.hours[0]?.hour
  const until = day.hours.length ? day.hours[day.hours.length - 1].hour : null
  const stats = [
    { value: grouped(day.finished), words: day.finished === 1 ? 'job finished' : 'jobs finished' },
    { value: grouped(day.core_hours), words: 'core-hours of computing' },
    day.gpu_hours > 0 && { value: grouped(day.gpu_hours), words: 'GPU-hours' },
  ].filter(Boolean)
  return (
    <section aria-label={dayName(day.date)} className="nd-scene" style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 28, minHeight: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 24 }}>
        <h2 className="nd-serif" style={{ margin: 0, fontSize: 52 }}>{dayName(day.date)}</h2>
        <BackButton onClick={onBack}>The week</BackButton>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(${stats.length + 1}, minmax(0, 1fr))`, gap: 28 }}>
        {stats.map((s) => (
          <div key={s.words} className="nd-card" style={{ padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span className="nd-serif" style={{ fontSize: 64, lineHeight: 1 }}>{s.value}</span>
            <span style={{ fontSize: 26, color: C.muted }}>{s.words}</span>
          </div>
        ))}
        <div className="nd-card" style={{ padding: '22px 28px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <span style={{ fontSize: 26, color: C.muted }}>Where the computing ran</span>
          {day.clusters.length ? day.clusters.map((c) => (
            <div key={c.name} style={{ display: 'grid', gridTemplateColumns: '150px minmax(0, 1fr) 80px', alignItems: 'center', gap: 14, fontSize: 26 }}>
              <span>{c.name}</span>
              <div aria-hidden="true" style={{ height: 20, borderRadius: 6, background: C.track, overflow: 'hidden' }}>
                <div style={{ height: 20, width: `${c.pct}%`, background: C.accent, borderRadius: 6 }} />
              </div>
              <span style={{ textAlign: 'right' }}>{c.pct}%</span>
            </div>
          )) : <span style={{ fontSize: 26 }}>No jobs ended this day</span>}
        </div>
      </div>
      <figure className="nd-card" style={{ margin: 0, flex: 1, padding: '24px 32px 16px', display: 'flex', flexDirection: 'column', gap: 10, minHeight: 0 }}>
        <figcaption style={{ display: 'flex', justifyContent: 'space-between', fontSize: 28 }}>
          <span>Cores running jobs, hour by hour</span>
          {day.busiest && <span style={{ color: C.muted }}>busiest at {at(day.busiest.hour)}: {grouped(day.busiest.cores)} cores</span>}
        </figcaption>
        {since && (
          <TimeChart series={[{ points: hourPoints(day.hours), colour: C.accent, label: 'cores' }]} since={since}
                     until={until} unit="" width={1700} height={300} gapMs={HOURLY_GAP} label={`Cores running jobs on ${dayName(day.date)}, hour by hour.`} />
        )}
      </figure>
    </section>
  )
}

// ── Getting better, explained ──

export function ExplainView({ card, better, onBack }) {
  const e = EXPLAIN[card.key] || {}
  return (
    <section aria-label={card.what} className="nd-scene" style={{ flex: 1, display: 'grid', gridTemplateColumns: '560px minmax(0, 1fr)', gap: 48, minHeight: 0 }}>
      <article className="nd-card" style={{ padding: 40, display: 'flex', flexDirection: 'column', gap: 24 }}>
        <h2 style={{ margin: 0, fontSize: 34, fontWeight: 500, lineHeight: 1.25 }}>{card.what}</h2>
        <span className="nd-serif" style={{ fontSize: 112, lineHeight: 1, color: card.better ? C.live : C.text }}>{card.change}</span>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 30 }}>
          <span><span style={{ color: C.muted }}>before:</span> {card.before}</span>
          <span><span style={{ color: C.muted }}>now:</span> {card.now}</span>
        </div>
        <p style={{ margin: 'auto 0 0', fontSize: 24, color: C.muted }}>{comparedWords(better)}</p>
      </article>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 28, minHeight: 0 }}>
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}><BackButton onClick={onBack}>All three</BackButton></div>
        {[['What it is', e.what], ['How it is figured', e.how], ['Why it matters', e.why]].map(([h, t]) => t && (
          <div key={h} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <h3 className="nd-serif" style={{ margin: 0, fontSize: 36, color: C.accentSoft }}>{h}</h3>
            <p style={{ margin: 0, fontSize: 32, lineHeight: 1.4 }}>{t}</p>
          </div>
        ))}
      </div>
    </section>
  )
}

// ── What a cluster is made of, with the numbers of this moment ──

export function ClusterExplainer({ data, onBack, back = 'Start here', touch = true }) {
  const [part, setPart] = useState(null)              // a part touched (1.84.0): its own view
  const t = data?.now?.totals || {}
  const sites = data?.now?.sites || []
  const nodes = sites.filter((s) => !s.stale).reduce((n, s) => n + (s.nodes?.total || 0), 0)
  const wait = data?.week?.wait_median_minutes
  const tiles = [
    ['node', 'A node', `One computer in a rack, with many cores and lots of memory: ${grouped(nodes)} of them, across ${t.clusters === 1 ? 'one cluster' : `${grouped(t.clusters)} clusters`}.`],
    ['core', 'A core', `One worker inside a node: a node has dozens. ${grouped(t.in_use)} of the ${grouped(t.cores)} cores in service are running jobs this minute.`],
    t.gpus > 0 && ['gpu', 'A GPU', `A graphics processor, thousands of small workers at once: for AI, images and simulations. ${grouped(t.gpus_in_use)} of ${grouped(t.gpus)} are in use.`],
    ['job', 'A job', `Work someone asks the cluster to do: a script, with the cores, memory and time it needs. ${grouped(t.running)} running now.`],
    ['queue', 'The queue', `Slurm starts each job where what it asked for is free; when nothing is, the job waits its turn. ${grouped(t.pending)} waiting now${wait != null ? `; usually ${waitWords(wait)} this week` : ''}.`],
  ].filter(Boolean)
  if (part) return <PartView part={part} data={data} onBack={() => setPart(null)} />
  return (
    <section aria-label="What a cluster is made of" className="nd-scene" style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 22, minHeight: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 24 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <h2 className="nd-serif" style={{ margin: 0, fontSize: 56 }}>What a cluster is made of</h2>
          <p style={{ margin: 0, fontSize: 28, color: C.muted }}>
            Many computers working as one, for work too big for a laptop. The numbers are this minute's.
            {touch && ' Touch one to see it.'}
          </p>
        </div>
        <BackButton onClick={onBack}>{back}</BackButton>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: `repeat(${tiles.length > 4 ? 3 : 2}, minmax(0, 1fr))`, gridAutoRows: 'minmax(0, 1fr)',
                    gap: 20, flex: 1, minHeight: 0 }}>
        {tiles.map(([key, h, text]) => {
          const body = (
            <>
              <h3 className="nd-serif" style={{ margin: 0, fontSize: 36, color: C.accentSoft, display: 'flex', alignItems: 'center',
                                                 justifyContent: 'space-between', gap: 12 }}>
                {h}
                {touch && (
                  <svg aria-hidden="true" width="30" height="30" viewBox="0 0 24 24" fill="none" stroke={C.muted}
                       strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 6l6 6-6 6" /></svg>
                )}
              </h3>
              <p style={{ margin: 0, fontSize: 26, lineHeight: 1.35 }}>{text}</p>
            </>
          )
          const style = { padding: '20px 28px', display: 'flex', flexDirection: 'column', gap: 8, overflow: 'hidden' }
          return touch ? (
            <button key={key} type="button" className="nd-card" data-control onClick={() => setPart(key)} style={style}
                    aria-label={`${h}: ${text} Touch to see it.`}>{body}</button>
          ) : <article key={key} className="nd-card" style={style}>{body}</article>
        })}
      </div>
    </section>
  )
}

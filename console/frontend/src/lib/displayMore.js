// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The corridor display, touched (fix 103): what a node, a partition, a day of
// the week and a card of Getting better say when someone touches them, in
// words a passer-by reads, and the charts' shapes. No fetching here.
import { grouped, localDate, niceTop, waitWords } from './display.js'

const WEEKDAY = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
  'November', 'December']
const LAPTOP_CORES = 4

// "3 PM", "12:40 AM": a time of day, said.
export function at(text) {
  const d = text instanceof Date ? text : localDate(text)
  if (!d) return ''
  const h = d.getHours() % 12 || 12
  const m = d.getMinutes()
  return `${h}${m ? `:${String(m).padStart(2, '0')}` : ''} ${d.getHours() < 12 ? 'AM' : 'PM'}`
}

export function dayName(date) {
  const d = localDate(`${date}T12:00`)
  return d ? `${WEEKDAY[d.getDay()]}, ${MONTH[d.getMonth()]} ${d.getDate()}` : date
}

// The query a touched thing asks /api/display/more.
export function moreQuery(p) {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) if (v != null && v !== false) q.set(k, v === true ? '1' : String(v))
  return `/api/display/more?${q}`
}

// ── A node ──

export function nodeTitle(d) {
  return d.kind === 'lab' ? "One of a lab's own nodes" : d.kind === 'gpu' ? 'A GPU node' : 'A compute node'
}

export function nodeLabel(d) {
  return d.name || `node ${d.i + 1} of ${d.n}`
}

export function specWords(d) {
  const parts = [`${grouped(d.cores)} cores`]
  if (d.memory_gb) parts.push(`${grouped(d.memory_gb)} GB of memory`)
  if (d.gpus) parts.push(`${d.gpus} ${d.gpu_model ? `${d.gpu_model} ` : ''}GPU${d.gpus === 1 ? '' : 's'}`)
  return parts.join(' · ')
}

export function nodeNowWords(d) {
  if (d.now?.out) return 'Out of service now'
  if (!d.now?.in_use) return `Idle now: none of its ${grouped(d.cores)} cores running a job`
  return `${grouped(d.now.in_use)} of its ${grouped(d.cores)} cores running jobs now`
}

// Its day: how busy, and what that much computing is, in a laptop's terms.
export function workWords(d) {
  if (d.busy_pct == null) return 'No readings of its cores in the last 24 hours.'
  if (!d.core_hours) return 'Its cores ran no jobs in the last 24 hours.'
  const days = d.core_hours / LAPTOP_CORES / 24
  const laptop = days >= 2 ? `${Math.round(days)} days` : `${Math.round(days * 24)} hours`
  return `Its cores ran jobs ${d.busy_pct}% of the time it was in service: ${grouped(d.core_hours)} core-hours, `
    + `what a ${LAPTOP_CORES}-core laptop would need ${laptop} flat out to do.`
}

export function jobWords(jobs) {
  if (!jobs) return ''
  if ('few' in jobs) return jobs.few ? "A few people's jobs ran here: too few to count on a screen in a hallway." : 'No jobs ran here in the last 24 hours.'
  const s = (n, w) => `${grouped(n)} ${w}${n === 1 ? '' : 's'}`
  if (!jobs.started && !jobs.ended) return jobs.running ? `${s(jobs.running, 'job')} running here all day.` : 'No jobs started or ended here in the last 24 hours.'
  return `${s(jobs.started, 'job')} started here and ${grouped(jobs.ended)} ended`
    + (jobs.running ? `; ${grouped(jobs.running)} running now.` : '.')
}

// When it wasn't computing: "Down 2:10 AM to 5:40 AM", "Not reporting since 4 PM".
export function spanText(span, now = new Date()) {
  const what = span.what.charAt(0).toUpperCase() + span.what.slice(1)
  const a = localDate(span.from)
  const z = span.until ? localDate(span.until) : null
  if (z && now - z < 60000) return `${what} since ${at(a)}`
  return z ? `${what} from ${at(a)} to ${at(z)}` : `${what} since ${at(a)}`
}

export function warmWords(d) {
  const out = []
  if (d.warmest) out.push(`its warmest, ${d.warmest.c} °C inside, at ${at(d.warmest.at)}`)
  if (d.warmest_gpu) out.push(`its GPUs' warmest, ${d.warmest_gpu.c} °C, at ${at(d.warmest_gpu.at)}`)
  if (!out.length) return ''
  const s = out.join('; ')
  return s.charAt(0).toUpperCase() + s.slice(1) + '.'
}

// ── A partition ──

export function partitionTitle(d) {
  return d.labs != null ? `Lab nodes (${d.labs} lab${d.labs === 1 ? '' : 's'})` : d.name
}

export function partitionNow(d) {
  const parts = [`${grouped(d.nodes)} node${d.nodes === 1 ? '' : 's'}`, `${grouped(d.in_use)} of ${grouped(d.cores)} cores in use now`]
  if (d.gpus) parts.push(`${d.gpus} GPUs`)
  if (d.out) parts.push(`${d.out} out of service`)
  return parts.join(' · ')
}

export function partitionWeek(d) {
  const w = d.week || {}
  if ('few' in w) return [w.few ? 'Too few people ran jobs here this week to say how long they waited or ran.' : 'No jobs ended here this week.']
  const out = [`${grouped(w.jobs)} jobs ended here this week, from ${grouped(w.people)} people.`]
  if (w.wait_median != null) {
    out.push(w.wait_median < 1
      ? `Most started within a minute${w.wait_p90 != null && w.wait_p90 >= 1 ? `; 9 in 10 within ${waitWords(w.wait_p90)}` : ''}.`
      : `Half started within ${waitWords(w.wait_median)}; 9 in 10 within ${waitWords(w.wait_p90)}.`)
  }
  if (w.run_median != null) out.push(`A typical job ran ${waitWords(w.run_median)}.`)
  if (d.labs != null) out.push("A lab's own nodes run its people's jobs first; when it isn't using them, others' jobs can.")
  return out
}

// ── A day of the week ──

export function dayOf(week, date) {
  const d = (week?.days || []).find((x) => x.date === date)
  const hours = (week?.hours || []).filter((h) => h.hour.startsWith(date))
  const seen = hours.filter((h) => h.cores != null)
  return {
    ...(d || { date, finished: 0, core_hours: 0, gpu_hours: 0, clusters: [] }),
    hours,
    busiest: seen.length ? seen.reduce((a, b) => (b.cores > a.cores ? b : a)) : null,
  }
}

// The day under x on the week's chart (its hours spread from x0 to x1).
export function dayAt(week, x, x0, x1) {
  const hours = week?.hours || []
  if (!hours.length || x < x0 || x > x1) return null
  const i = Math.round(((x - x0) / (x1 - x0)) * (hours.length - 1))
  return hours[Math.max(0, Math.min(hours.length - 1, i))].hour.slice(0, 10)
}

// The week's days, each a band of the chart: [{date, from, to}] in x.
export function dayBands(week, x0, x1) {
  const hours = week?.hours || []
  if (hours.length < 2) return []
  const step = (x1 - x0) / (hours.length - 1)
  const bands = []
  hours.forEach((h, i) => {
    const date = h.hour.slice(0, 10)
    const x = x0 + i * step
    const last = bands[bands.length - 1]
    if (last && last.date === date) last.to = x + step / 2
    else bands.push({ date, from: Math.max(x0, x - step / 2), to: x + step / 2 })
  })
  bands[bands.length - 1].to = Math.min(x1, bands[bands.length - 1].to)
  return bands
}

// ── Getting better, explained ──

export const EXPLAIN = {
  cores_used_pct: {
    what: 'A job asks for cores, and they are kept for it while it runs, used or not.',
    how: 'For each job that ended, the cores it used on average, as a share of those it asked for: all the jobs together.',
    why: 'Cores asked for and left idle are cores someone else is waiting for. Asking for what a job uses lets more jobs run at once.',
  },
  memory_used_pct: {
    what: 'A job asks for memory too, kept for it whether it fills it or not.',
    how: 'For each job that ended, the most memory it held, as a share of what it asked for: all the jobs together.',
    why: "Memory asked for and unused can keep another job from starting on a node with cores to spare.",
  },
  failed_pct: {
    what: 'Jobs that ended in failure: an error, out of time, or out of memory.',
    how: 'Of the jobs that ended, the share that failed. Lower is better.',
    why: 'A failed job is time in the queue and computing spent for nothing, and often a hint the job asked for too little.',
  },
}

export function comparedWords(better) {
  const b = better?.before?.finished
  const a = better?.after?.finished
  if (b == null || a == null) return ''
  return `${grouped(b)} jobs in the 30 days before, ${grouped(a)} in the last 30.`
}

// ── Charts ──

// Points [[time, value]] over [since, until] in a box: a line (and its area)
// that stops where there are no readings (a gap of more than ``gapMs``), hour
// ticks every ``every`` hours, and bands for ``spans`` (out of service).
export function timeChart(points, box, { since, until, top, gapMs = 30 * 60000, every = 6, spans = [] } = {}) {
  const { x0, x1, y0, y1 } = box
  const t0 = localDate(since)?.getTime()
  const t1 = localDate(until)?.getTime()
  if (!t0 || !t1 || t1 <= t0) return { line: '', area: '', ticks: [], bands: [], top: top || 100 }
  const pts = (points || []).map(([t, v]) => [localDate(t)?.getTime(), v]).filter(([t, v]) => t && v != null)
  const max = top || niceTop(Math.max(1, ...pts.map(([, v]) => v)))
  const x = (t) => x0 + ((x1 - x0) * (t - t0)) / (t1 - t0)
  const y = (v) => y0 - ((y0 - y1) * Math.min(v, max)) / max
  let line = ''
  let area = ''
  let run = []
  const flush = () => {
    if (!run.length) return
    const p = run.map(([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`)
    line += `M${p.join(' L')} `
    area += `M${x(run[0][0]).toFixed(1)},${y0} L${p.join(' L')} L${x(run[run.length - 1][0]).toFixed(1)},${y0} Z `
    run = []
  }
  for (const p of pts) {
    if (run.length && p[0] - run[run.length - 1][0] > gapMs) flush()
    run.push(p)
  }
  flush()
  const ticks = []
  const first = new Date(t0)
  first.setMinutes(0, 0, 0)
  for (let t = first.getTime() + 3600000; t <= t1; t += 3600000) {
    const d = new Date(t)
    if (d.getHours() % every === 0) ticks.push({ x: x(t), text: at(d) })
  }
  const bands = (spans || []).map((s) => {
    const a = Math.max(t0, localDate(s.from)?.getTime() || t0)
    const z = Math.min(t1, s.until ? localDate(s.until)?.getTime() || t1 : t1)
    return z > a ? { x: x(a), w: x(z) - x(a), what: s.what } : null
  }).filter(Boolean)
  return { line: line.trim(), area: area.trim(), ticks, bands, top: max, y }
}

// Readings [[time, value]] averaged over ``minutes`` (fix 105): GPUs' use read
// every few minutes swings from 0 to 100 and back, which drawn as is reads as
// noise; each average sits at its interval's middle. Intervals without a
// reading stay out, so the chart's gaps stay gaps.
export function smooth(points, minutes = 30) {
  const step = minutes * 60000
  const sums = new Map()
  for (const [t, v] of points || []) {
    const d = localDate(t)
    if (!d || v == null) continue
    const k = Math.floor(d.getTime() / step)
    const s = sums.get(k) || [0, 0]
    sums.set(k, [s[0] + v, s[1] + 1])
  }
  const pad = (n) => String(n).padStart(2, '0')
  const text = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
  return [...sums].sort((a, b) => a[0] - b[0])
    .map(([k, [sum, n]]) => [text(new Date(k * step + step / 2)), Math.round((sum / n) * 10) / 10])
}

// Hourly [{hour, cores}] as points for timeChart.
export function hourPoints(hours) {
  return (hours || []).map((h) => [h.hour, h.cores])
}

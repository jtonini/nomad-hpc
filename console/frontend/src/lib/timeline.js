// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// A node's timeline (fix 101): /api/v1/node's answer as the page draws it.
// Every chart takes the same rows (one per step), so moving the cursor on
// one shows the same moment on all of them (Recharts' syncId), and every
// chart carries the same marks: spans (down, drained, maintenance, a gap in
// the readings) and moments (a job started or ended, out of memory, power,
// an alert).

export const RANGES = [
  { id: '6h', label: '6 hours', hours: 6 },
  { id: '24h', label: '24 hours', hours: 24 },
  { id: '3d', label: '3 days', hours: 72 },
  { id: '7d', label: '7 days', hours: 168 },
  { id: '30d', label: '30 days', hours: 720 },
]

// The charts, in order: each a group of series drawn together.
export const GROUPS = [
  { id: 'cpu', title: 'Cores', unit: '%', keys: ['cpu_alloc_pct', 'load_pct'] },
  // In use by programs where the node's own reading is taken (nomad 1.47.1), else
  // held with the file cache counted (fix 116): nomad sends one or the other.
  { id: 'memory', title: 'Memory', unit: '%', keys: ['mem_alloc_pct', 'mem_used_pct', 'mem_held_pct'] },
  { id: 'gpu', title: 'GPUs', unit: '%', keys: ['gpu_busy_pct', 'gpu_mem_pct'] },
  { id: 'temperature', title: 'Temperature', unit: '°C', keys: ['temp_c', 'gpu_temp_c'] },
  { id: 'clock', title: 'CPU clock', unit: '%', keys: ['clock_pct'] },
  { id: 'disk', title: 'Local disk', unit: '%', keys: ['disk_used_pct'] },
]

// Lines: two in a chart are told apart without their colours, one solid and
// one dashed. What Slurm allocated and what is in use are drawn as on Nodes
// (fix 114): in use solid blue, allocated pale blue and dashed. They had been
// blue and green, so a node whose Slurm allocates no memory (hpc0) drew
// its memory in use in green, unlike everywhere else.
export const LINE = {
  cpu_alloc_pct: { colour: '#6366f1', dash: '6 4', opacity: 0.6 }, load_pct: { colour: '#818cf8' },
  mem_alloc_pct: { colour: '#6366f1', dash: '6 4', opacity: 0.6 }, mem_used_pct: { colour: '#818cf8' },
  // Held with the file cache counted: not "in use", so dotted and pale (fix 116).
  mem_held_pct: { colour: '#94a3b8', dash: '2 3' },
  gpu_busy_pct: { colour: '#818cf8' }, gpu_mem_pct: { colour: '#2dd4bf', dash: '6 4' },
  temp_c: { colour: '#f59e0b' }, gpu_temp_c: { colour: '#f472b6', dash: '6 4' },
  clock_pct: { colour: '#818cf8' }, disk_used_pct: { colour: '#818cf8' },
}

// What happened, as the page names and marks it.
export const KINDS = {
  state: { label: 'In or out of service', colour: '#ef4444', span: true },
  maintenance: { label: 'Maintenance', colour: '#60a5fa', span: true },
  gap: { label: 'No readings', colour: '#94a3b8', span: true },
  job: { label: 'Jobs', colour: '#22c55e' },
  oom: { label: 'Out of memory', colour: '#f97316' },
  power: { label: 'Power', colour: '#eab308' },
  alert: { label: 'Alerts', colour: '#ef4444' },
}

// "2026-11-10T14:05" (the site's local time) as milliseconds, read as local.
export function ms(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(text || ''))
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)).getTime() : null
}

export function localIso(t) {
  const d = new Date(t)
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

// The window the address asks for: ?from= &to=, else ?range= (24h), up to now.
export function windowOf(params, now = Date.now()) {
  const from = ms(params.get('from'))
  const to = ms(params.get('to'))
  if (from != null && to != null && to > from) return { from, to, range: null }
  const r = RANGES.find((x) => x.id === params.get('range')) || RANGES[1]
  const end = Math.floor(now / 60000) * 60000
  return { from: end - r.hours * 3600000, to: end, range: r.id }
}

export function query(site, node, win) {
  const q = new URLSearchParams({ site, node })
  if (win.range) q.set('hours', String(RANGES.find((r) => r.id === win.range).hours))
  else { q.set('from', localIso(win.from)); q.set('to', localIso(win.to)) }
  return q.toString()
}

// One row per step, every series in it (null where it has no reading, so a
// line breaks there rather than bridging it): the charts all take these
// rows. Where no series has a reading for longer than a step and a half (a
// gap; the node out of service), a row of nulls breaks every line.
export function rows(series, stepMs = 0) {
  const keys = Object.keys(series || {})
  const at = new Map()
  const blank = (x) => Object.fromEntries([['t', x], ...keys.map((k) => [k, null])])
  for (const key of keys) {
    for (const [t, v] of series[key]) {
      const x = ms(t)
      if (x == null) continue
      if (!at.has(x)) at.set(x, blank(x))
      at.get(x)[key] = v
    }
  }
  const sorted = [...at.values()].sort((a, b) => a.t - b.t)
  if (!stepMs) return sorted
  const out = []
  sorted.forEach((r, i) => {
    if (i && r.t - sorted[i - 1].t > 1.5 * stepMs) out.push(blank(sorted[i - 1].t + stepMs))
    out.push(r)
  })
  return out
}

// Ticks at round times: every hour up to every week, a dozen at most,
// on the hour or at midnight (local time).
const TICK_HOURS = [1, 2, 3, 6, 12, 24, 48, 168]
export function ticksFor(from, to) {
  const hours = (to - from) / 3600000
  const every = TICK_HOURS.find((h) => hours / h <= 12) || 168
  const d = new Date(from)
  d.setMinutes(0, 0, 0)
  if (every >= 24) d.setHours(0)
  else d.setHours(Math.floor(d.getHours() / every) * every)
  const out = []
  for (let t = d.getTime(); t <= to; ) {
    if (t >= from) out.push(t)
    const next = new Date(t)
    if (every >= 24) next.setDate(next.getDate() + every / 24)
    else next.setHours(next.getHours() + every)
    t = next.getTime()
  }
  return out
}

export function shownGroups(data) {
  const have = new Set(Object.keys(data?.series || {}))
  return GROUPS.map((g) => ({ ...g, keys: g.keys.filter((k) => have.has(k)) })).filter((g) => g.keys.length)
}

// The marks the charts carry: spans and moments, of the kinds switched on.
export function marks(events, on = {}) {
  const spans = []
  const moments = []
  for (const e of events || []) {
    const kind = KINDS[e.kind]
    if (!kind || on[e.kind] === false) continue
    const x = ms(e.at)
    if (x == null) continue
    if (kind.span && e.until) {
      spans.push({ x1: x, x2: ms(e.until), kind: e.kind, colour: kind.colour, text: e.text })
    } else if (!kind.span) {
      const failed = e.kind === 'job' && e.what === 'ended' && e.state && e.state !== 'COMPLETED'
      moments.push({ x, kind: e.kind, colour: failed ? '#ef4444' : e.kind === 'job' && e.what === 'ended' ? '#94a3b8' : kind.colour,
                     text: e.text })
    }
  }
  return { spans, moments }
}

// Too many jobs to draw a line for each: they stay in the table.
export const JOB_LINES_MOST = 60

export function counts(events) {
  const out = {}
  for (const e of events || []) out[e.kind] = (out[e.kind] || 0) + 1
  return out
}

const DAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

export function tick(t, spanHours) {
  const d = new Date(t)
  const hm = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
  if (spanHours <= 30) return hm
  if (spanHours <= 24 * 8) return `${DAY[d.getDay()]} ${d.getHours()}:00`
  return `${d.getMonth() + 1}/${d.getDate()}`
}

export function when(t) {
  const d = new Date(typeof t === 'number' ? t : ms(t))
  if (Number.isNaN(d.getTime())) return String(t || '')
  return `${DAY[d.getDay()]} ${d.getMonth() + 1}/${d.getDate()} ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function value(v, unit) {
  if (v == null) return '—'
  return unit === '°C' ? `${Math.round(v)} °C` : `${Math.round(v)}%`
}

// A chart's figures in words, for a screen reader: lowest, average, highest.
export function said(points, label, unit) {
  const vs = (points || []).map((p) => p[1]).filter((v) => v != null)
  if (!vs.length) return `${label}: no readings`
  const lo = Math.min(...vs)
  const hi = Math.max(...vs)
  const mean = vs.reduce((a, b) => a + b, 0) / vs.length
  return `${label}: from ${value(lo, unit)} to ${value(hi, unit)}, ${value(mean, unit)} on average`
}

// When a line's first reading in the window comes well after the window
// starts (fix 123): the memory programs use is read since nomad 1.47.1, so on
// a window reaching further back its line begins partway, and the gap before
// it is no reading, not none in use. That moment (ms), else null.
export function startsLate(points, from, stepMs = 0) {
  const first = (points || []).find((p) => p && p[1] != null)
  if (!first) return null
  const x = ms(first[0])
  return x != null && x - from > Math.max(2 * stepMs, 3600000) ? x : null
}

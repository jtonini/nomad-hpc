// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The corridor display (fix 99): what its scenes say, worked out from
// /api/display's answer. The words and numbers only; DisplayScreen draws them.

// Colours on the screen's dark ground (#0b0b10): text 7:1 or more, nodes
// told apart by shape as well (idle: an outline; out of service: dashed,
// with a cross), and the counts under each grid in words.
// Fix 136: the library's screen's look -- warm graphite, cream type, a gold
// and a sage, hairlines -- every text colour 7:1 or more on the lit ground
// with a panel over it (#212327), the node greens 3:1 or more and apart.
export const COLOURS = {
  ground: '#111214', card: 'rgba(243, 239, 230, 0.035)', line: 'rgba(243, 239, 230, 0.16)', text: '#f3efe6',
  muted: '#bdb6aa', soft: '#d9d3c8', accent: '#e2bf7d', accentSoft: '#eedbb2', live: '#9fd4ae',
  outline: '#8d877c', bar: '#8f8a80', track: '#26282b', long: '#eba878', plate: '#26282b', chosen: '#34503e',
  chosenEdge: '#9fd4ae',
}
export const RAMP = [null, '#3a7a71', '#4f9a8e', '#7cc3b5', '#c4e8de']
export const SCENE_NAMES = { intro: 'What it is', now: 'Now', week: 'This week', better: 'Getting better', start: 'Start here' }
// Getting better (better) is shown only where nomad.toml lists it (1.84.0): it is the staff's more than a hallway's.

// What it is (1.84.0): the first scene, for someone who has never used a
// cluster. A typical laptop's cores, to say how many laptops' worth the
// clusters hold; and what people here use it for unless nomad.toml says
// ([console.display] examples).
export const LAPTOP_CORES = 8
export const EXAMPLES = ['simulate molecules', 'read genomes', 'train AI models', 'teach programming']
const MAX_DOTS = 4000

// The cores as a field of dots: how many cores a dot is (one, unless there
// are more than MAX_DOTS), how many dots, how many lit (at work now), and
// how they sit in a box w x h: the pitch, the radius, the columns. Which
// dots are lit is scattered, the same ones each time for the same counts,
// so a few more at work lights a few more and moves none.
export function coreDots(cores, inUse, w, h) {
  const total = Math.max(0, Math.round(cores || 0))
  const per = total > MAX_DOTS ? Math.ceil(total / MAX_DOTS) : 1
  const n = Math.ceil(total / per)
  const lit = Math.min(n, Math.max(0, Math.round((inUse || 0) / per)))
  if (!n) return { per, n: 0, lit: 0, pitch: 0, r: 0, cols: 0, rows: 0, on: new Set() }
  let pitch = Math.min(44, Math.floor(Math.sqrt((w * h) / n)))
  while (pitch > 4 && Math.floor(w / pitch) * Math.floor(h / pitch) < n) pitch -= 1
  const cols = Math.max(1, Math.floor(w / pitch))
  const rows = Math.ceil(n / cols)
  const order = Array.from({ length: n }, (_, i) => i)
    .sort((a, b) => (Math.imul(a + 1, 2654435761) >>> 0) - (Math.imul(b + 1, 2654435761) >>> 0))
  return { per, n, lit, pitch, r: Math.max(1.5, pitch * 0.32), cols, rows, on: new Set(order.slice(0, lit)) }
}

// "simulate molecules, read genomes and train AI models".
export function listWords(items) {
  const xs = (items || []).map((x) => String(x).trim()).filter(Boolean)
  if (xs.length < 2) return xs[0] || ''
  return `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`
}

// How many laptops' worth of cores, rounded as one says it: "about 50".
export function laptopsWorth(cores, laptop = LAPTOP_CORES) {
  const n = (cores || 0) / laptop
  if (n < 2) return null
  if (n < 20) return `${Math.round(n)}`
  const step = n < 200 ? 10 : n < 2000 ? 50 : 100
  return `about ${grouped(Math.round(n / step) * step)}`
}

// The scene's live line: "Right now: 213 of 384 cores at work, on 27 jobs."
export function atWorkWords(t) {
  const x = t || {}
  if (!x.cores) return 'No cluster is reporting right now.'
  const jobs = x.running ? `, on ${grouped(x.running)} ${x.running === 1 ? 'job' : 'jobs'}` : ''
  return `Right now: ${grouped(x.in_use || 0)} of ${grouped(x.cores)} cores at work${jobs}.`
}

export function nodeLook(level, stale = false) {
  if (level === 'out') return { fill: 'transparent', edge: `2px dashed ${COLOURS.outline}`, out: true }
  if (stale || !level) return { fill: COLOURS.card, edge: `2px solid ${COLOURS.outline}`, out: false }
  return { fill: RAMP[Math.min(4, Math.max(1, level))], edge: '2px solid transparent', out: false }
}

export const grouped = (n) => (n == null ? '—' : Math.round(n).toLocaleString('en-US'))

export function waitWords(minutes) {
  if (minutes == null) return '—'
  if (minutes < 1) return 'under a minute'
  if (minutes < 59.5) return `${Math.round(minutes)} min`
  if (minutes < 60 * 48) {
    const h = Math.floor(minutes / 60)
    const m = Math.round(minutes - h * 60)
    return m && h < 10 ? `${h} h ${m} min` : `${Math.round(minutes / 60)} h`
  }
  const d = Math.round(minutes / 1440)
  return d === 1 ? '1 day' : `${d} days`
}

export function ago(minutes) {
  if (minutes == null) return 'never'
  if (minutes < 60) return `${Math.max(1, Math.round(minutes))} min ago`
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`
  return `${Math.round(minutes / 1440)} days ago`
}

export function countsText(nodes) {
  const n = nodes || {}
  return [n.busy ? `${n.busy} busy` : null, n.idle ? `${n.idle} idle` : null,
    n.out ? `${n.out} out of service` : null].filter(Boolean).join(' · ') || 'no nodes'
}

export function gridLabel(site) {
  const total = site?.nodes?.total || 0
  if (site?.stale) return `${site.name}: ${total} nodes, not reporting since ${ago(site.age_minutes)}`
  const g = gpuSummary(site)
  return `${site.name}: ${total} nodes, ${countsText(site.nodes)}${g ? `; ${g}` : ''}`
}

// ── GPU nodes (fix 105): a mark for each GPU, its shape the GPUs' model ──

export const GPU_SHAPES = ['circle', 'triangle', 'diamond', 'square', 'hexagon']

// The GPU models on the screen, each with its shape, in the order first met
// (cluster by cluster, node by node): the same model, the same shape, on every scene.
export function gpuShapes(sites) {
  const shapes = new Map()
  for (const s of sites || []) {
    for (const g of s?.nodes?.gpus || []) {
      const model = g ? g[0] || '' : null
      if (model != null && !shapes.has(model)) shapes.set(model, GPU_SHAPES[shapes.size % GPU_SHAPES.length])
    }
  }
  return shapes
}

// "2 A100 GPUs", "1 GPU"
export function gpuWords(g) {
  if (!g) return ''
  const [model, n] = g
  return `${n} ${model ? `${model} ` : ''}GPU${n === 1 ? '' : 's'}`
}

// "6 of them with GPUs: 4 with A100s, 2 with L40Ss"
export function gpuSummary(site) {
  const list = (site?.nodes?.gpus || []).filter(Boolean)
  if (!list.length) return ''
  const by = new Map()
  for (const [model] of list) by.set(model || '', (by.get(model || '') || 0) + 1)
  const parts = [...by].map(([m, n]) => `${n} with ${m ? `${m}s` : 'GPUs'}`)
  const head = `${list.length} of them with GPUs`
  return by.size > 1 || [...by.keys()][0] ? `${head}: ${parts.join(', ')}` : head
}

// A node, in words: "Node 16 of 30, with 2 A100 GPUs: running jobs".
export function nodeWords(site, i) {
  const lv = site?.nodes?.levels?.[i]
  const g = site?.nodes?.gpus?.[i]
  const state = lv === 'out' ? 'out of service' : lv ? 'running jobs' : 'idle'
  return `Node ${i + 1} of ${site?.nodes?.total || 0}${g ? `, with ${gpuWords(g)}` : ''}: ${state}`
}

// The marks on a node of ``size`` px: on a cluster's own scene (squares of
// 48 px and more), one for each GPU up to four, along its bottom edge, and
// past four (or where they wouldn't fit) one mark and the number; on the
// smaller squares of Now, one mark only, its shape the model (in a corner,
// or in the middle of a square too small for a corner).
export function gpuMarks(count, size) {
  if (!count) return null
  if (size < 28) return { n: 1, mark: Math.max(4, Math.round(size * 0.42)), gap: 2, more: null, pad: 0 }
  if (size < 48) return { n: 1, mark: Math.max(7, Math.round(size * 0.26)), gap: 2, more: null, pad: Math.round(size * 0.12) }
  const mark = Math.max(6, Math.round(size * 0.17))
  const gap = Math.max(2, Math.round(mark / 4))
  const pad = Math.max(3, Math.round(size * 0.09))
  const fits = count <= 4 && count * mark + (count - 1) * gap <= size - 2 * pad
  return { n: fits ? count : 1, mark, gap, more: fits ? null : count, pad }
}

// The marks' colour: dark on the lighter greens, light on the dark ones and on the ground.
export function markColour(level, stale = false) {
  return !stale && level !== 'out' && level >= 2 ? COLOURS.plate : COLOURS.accentSoft
}

export function coresText(site) {
  const c = site.cores || {}
  const g = site.gpus || {}
  const cores = `${grouped(c.in_use)} of ${grouped(c.in_service)} cores`
  return g.count ? `${cores} · ${grouped(g.in_use)} of ${grouped(g.count)} GPUs` : cores
}

export function jobsText(site) {
  const q = site.queue || {}
  return [`${grouped(q.running || 0)} running`, q.pending ? `${grouped(q.pending)} waiting` : null]
    .filter(Boolean).join(' · ')
}

export const share = (part, whole) => (whole ? Math.max(0, Math.min(100, (100 * part) / whole)) : 0)

// The scenes the tour goes through: as nomad.toml lists them, less those
// with nothing to show yet. The preview keeps Getting better, to say why.
export function tour(data, preview = false) {
  const want = data?.settings?.scenes?.length ? data.settings.scenes : ['intro', 'now', 'week', 'start']
  const out = want.filter((s) => {
    if (s === 'better') return preview || !!data?.better?.ready
    if (s === 'week') return data?.week?.finished != null || (data?.week?.hours || []).some((h) => h.cores != null)
    return s in SCENE_NAMES
  })
  return out.length ? out : ['now']
}

// The screen's key, from its address's #key=... (never sent to a server).
export function keyFrom(hash) {
  const m = /(?:^#|&)key=([^&]+)/.exec(hash || '')
  if (!m) return ''
  try { return decodeURIComponent(m[1]).trim() } catch { return '' }
}

export function hostOf(link) {
  try { return new URL(link).host } catch { return String(link || '').replace(/^https?:\/\//, '').replace(/\/.*$/, '') }
}

const WEEKDAY = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December']

// "2026-11-10T14:00" (a site's local time) -> a Date, read as local.
export function localDate(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(text || ''))
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) : null
}

export function hourWords(text) {
  const d = localDate(text)
  if (!d) return ''
  const h = d.getHours()
  const when = h === 0 ? 'midnight' : h === 12 ? 'noon' : `${h % 12} ${h < 12 ? 'AM' : 'PM'}`
  return `${WEEKDAY[d.getDay()]} ${when}`
}

export function clock(d) {
  const h = d.getHours()
  return `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function timeWords(text) {
  const d = text instanceof Date ? text : localDate(text)
  if (!d) return ''
  return `${clock(d)} ${d.getHours() < 12 ? 'AM' : 'PM'}`
}

export function spanWords(since, until) {
  const a = localDate(since)
  const b = localDate(until)
  if (!a || !b) return 'The last seven days'
  const day = (d) => `${WEEKDAY[d.getDay()]} ${d.getDate()}`
  return a.getMonth() === b.getMonth()
    ? `${day(a)} to ${day(b)} ${MONTH[b.getMonth()]}`
    : `${day(a)} ${MONTH[a.getMonth()]} to ${day(b)} ${MONTH[b.getMonth()]}`
}

// A round top for the chart's scale: 1, 2 or 5 times a power of ten.
export function niceTop(v) {
  if (!v || v <= 0) return 10
  const p = 10 ** Math.floor(Math.log10(v))
  return [1, 2, 5, 10].map((k) => k * p).find((t) => t >= v)
}

// The week's chart, in the box {x0, x1, y0 (bottom), y1 (top)}.
export function weekChart(hours, box) {
  const { x0, x1, y0, y1 } = box
  const values = (hours || []).map((h) => h.cores)
  const seen = values.filter((v) => v != null)
  const top = niceTop(Math.max(0, ...seen))
  const step = values.length > 1 ? (x1 - x0) / (values.length - 1) : 0
  const y = (v) => y0 - ((y0 - y1) * v) / top
  // A gap where no cluster reported: the line stops rather than drawing zero.
  let line = ''
  let area = ''
  let run = []
  const flush = () => {
    if (!run.length) return
    const pts = run.map(([i, v]) => `${(x0 + i * step).toFixed(1)},${y(v).toFixed(1)}`)
    line += `M${pts.join(' L')} `
    const first = (x0 + run[0][0] * step).toFixed(1)
    const last = (x0 + run[run.length - 1][0] * step).toFixed(1)
    area += `M${first},${y0} L${pts.join(' L')} L${last},${y0} Z `
    run = []
  }
  values.forEach((v, i) => { if (v == null) flush(); else run.push([i, v]) })
  flush()
  const days = []
  ;(hours || []).forEach((h, i) => {
    const d = localDate(h.hour)
    if (d && d.getHours() === 12) days.push({ name: WEEKDAY[d.getDay()].slice(0, 3), x: x0 + i * step })
  })
  const at = (h) => {
    const i = (hours || []).indexOf(h)
    return i < 0 || h.cores == null ? null : { x: x0 + i * step, y: y(h.cores) }
  }
  return { line: line.trim(), area: area.trim(), top, ticks: [top, top / 2, 0].map((v) => ({ v, y: y(v) })), days, at }
}

const POINTS = (d) => {
  const r = Math.round(d)
  return r === 0 ? 'no change' : `${r > 0 ? '+' : '−'}${Math.abs(r)} point${Math.abs(r) === 1 ? '' : 's'}`
}

const CARDS = [
  { key: 'cores_used_pct', what: 'Of the cores jobs asked for, the share they used', up: true },
  { key: 'memory_used_pct', what: 'Of the memory jobs asked for, the share they used, leaving the rest free for others', up: true },
  { key: 'failed_pct', what: 'Jobs that failed, ran out of time or ran out of memory', up: false },
]

export function betterCards(better) {
  if (!better?.ready) return []
  return CARDS.filter((c) => (better.compared || []).includes(c.key)).map((c) => {
    const before = better.before[c.key]
    const now = better.after[c.key]
    const pct = (v) => `${Math.round(v)}%`
    return {
      key: c.key, what: c.what, change: POINTS(now - before), before: pct(before), now: pct(now),
      beforeW: `${share(before, 100)}%`, nowW: `${share(now, 100)}%`,
      // better: in the good direction by a point or more ("no change" is neither)
      better: Math.round(now - before) !== 0 && (c.up ? now > before : now < before),
    }
  })
}

// "Getting better" only when most of what is compared did; else it says so plainly.
export function betterTitle(better) {
  const n = (better?.compared || []).length
  return n && (better.improved || 0) * 2 > n ? 'Getting better' : 'How jobs have changed'
}

// The partition table of an opened cluster, row by row.
export function partitionRows(site) {
  return (site?.partitions || []).map((p) => ({
    name: p.kind === 'labs' ? `Lab nodes (${p.labs} lab${p.labs === 1 ? '' : 's'})`
      : p.kind === 'other' ? `Other partitions (${p.partitions})` : p.name,
    use: `${grouped(p.in_use)} of ${grouped(p.cores)}`,
    waiting: grouped(p.waiting || 0),
    wait: p.wait_minutes == null ? '—' : waitWords(p.wait_minutes),
    long: p.wait_minutes != null && p.wait_minutes >= 60,
  }))
}

// Node squares that fit `n` nodes in a box `width` x `height`: the largest of
// the sizes that does, with its gap.
export function squares(n, width, height, sizes = [40, 32, 24, 18, 14, 10]) {
  for (const s of sizes) {
    const gap = s >= 24 ? 8 : 4
    const across = Math.max(1, Math.floor((width + gap) / (s + gap)))
    if (Math.ceil(n / across) * (s + gap) - gap <= height) return { size: s, gap }
  }
  const s = sizes[sizes.length - 1]
  return { size: s, gap: 3 }
}

// What a cluster is made of, touched (1.84.0): the parts, in figures.

// Every live cluster's kinds of nodes, added up: [{nodes, cores, memory_gb, gpus, gpu_model}].
export function nodeKinds(data) {
  const out = new Map()
  for (const site of data?.now?.sites || []) {
    if (site.stale) continue
    for (const k of site.nodes?.kinds || []) {
      const key = [k.cores, k.memory_gb, k.gpus, k.gpu_model].join('|')
      const e = out.get(key) || { ...k, nodes: 0 }
      e.nodes += k.nodes
      out.set(key, e)
    }
  }
  return [...out.values()].sort((a, b) => b.nodes - a.nodes || a.cores - b.cores)
}

// The rows a part's picture has room for (1.84.1): the first max - 1 as they are, and the rest
// added up in one last row ({more: how many kinds, nodes/count: how many in all}).
export function fitRows(items, max, count = (x) => x.nodes) {
  const xs = items || []
  if (xs.length <= max) return xs
  const rest = xs.slice(max - 1)
  const more = { more: rest.length, nodes: 0, busy: 0, out: 0, count: 0 }
  for (const x of rest) {
    more.nodes += x.nodes || 0
    more.busy += x.busy || 0
    more.out += x.out || 0
    more.count += count(x) || 0
  }
  return [...xs.slice(0, max - 1), more]
}

// How many marks a row draws (at most cap: then each mark is several), and their pitch in w px.
export function marks(n, w, cap = 40, most = 44) {
  const per = n > cap ? Math.ceil(n / cap) : 1
  const shown = Math.ceil(n / per)
  return { per, shown, pitch: shown ? Math.max(8, Math.min(most, Math.floor(w / shown))) : most }
}

// A kind of node's spec, short: "52 cores · 376 GB · 4 GPUs (RTX 2080 Ti)".
export function specWords(k) {
  return [`${grouped(k.cores)} cores`, k.memory_gb ? `${grouped(k.memory_gb)} GB` : null,
    k.gpus ? `${k.gpus} ${k.gpus === 1 ? 'GPU' : 'GPUs'}${k.gpu_model ? ` (${k.gpu_model})` : ''}` : null]
    .filter(Boolean).join(' · ')
}

// "6 nodes: 32 cores, 128 GB of memory each" and, with GPUs, "and 4 GPUs (A100 40GB)".
export function kindWords(k) {
  const mem = k.memory_gb ? `, ${grouped(k.memory_gb)} GB of memory` : ''
  const gpu = k.gpus ? ` and ${k.gpus} ${k.gpus === 1 ? 'GPU' : 'GPUs'}${k.gpu_model ? ` (${k.gpu_model})` : ''}` : ''
  return `${grouped(k.nodes)} ${k.nodes === 1 ? 'node' : 'nodes'}: ${grouped(k.cores)} cores${mem}${gpu}${k.nodes === 1 ? '' : ' each'}`
}

// The GPUs, by model: [[model, how many]], the most first.
export function gpuModels(data) {
  const out = new Map()
  for (const k of nodeKinds(data)) {
    if (k.gpus) out.set(k.gpu_model || 'GPU', (out.get(k.gpu_model || 'GPU') || 0) + k.gpus * k.nodes)
  }
  return [...out].sort((a, b) => b[1] - a[1])
}

// A time in minutes as one says it of a job's run: "about 3 hours", "40 minutes".
export function runWords(minutes) {
  if (minutes == null) return null
  if (minutes < 1) return 'under a minute'
  if (minutes < 55) return `${Math.round(minutes)} minutes`
  const h = minutes / 60
  if (h < 1.5) return 'about an hour'
  if (h < 36) return `about ${Math.round(h)} hours`
  return `about ${Math.round(h / 24)} days`
}

// The job script the sketch shows: the week's typical job's request, as Slurm is asked.
export function scriptLines(typical) {
  const cores = Math.max(1, Math.round(typical?.cores || 4))
  const minutes = typical?.minutes || 120
  const hours = Math.max(1, Math.ceil((minutes * 1.5) / 60))
  return ['#!/bin/bash', `#SBATCH --cpus-per-task=${cores}`, `#SBATCH --mem=${cores * 4}G`,
    `#SBATCH --time=${String(hours).padStart(2, '0')}:00:00`, '', 'module load python', 'python analyse.py data/']
}

// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// What Slurm allocated on a node, and what is in use (fix 111). Allocated is
// what Slurm handed to jobs; in use is what the node is doing: its cores busy
// from its load average (at most all of them), its memory its total less what
// Slurm reports free. Pure, so tested.

const round = (x) => Math.round(Number(x))
const one = (x) => (Math.round(Number(x) * 10) / 10).toString()
const known = (x) => x != null && Number.isFinite(Number(x))

// For a node of the Nodes list ({cpus_total, cpu_alloc_percent, cpu_load,
// cpu_busy_percent, memory_gb, memory_alloc_percent, memory_used_percent}).
export function coresUse(n) {
  const alloc = known(n?.cpu_alloc_percent) ? round(n.cpu_alloc_percent) : null
  const busy = known(n?.cpu_busy_percent) ? round(n.cpu_busy_percent) : null
  const total = Number(n?.cpus_total) || null
  const parts = []
  if (alloc != null) parts.push(`${alloc}% allocated by Slurm`)
  if (busy != null) {
    parts.push(`about ${busy}% busy` + (known(n?.cpu_load) && total ? ` (load ${one(n.cpu_load)} on ${total} cores)` : ''))
  }
  return { alloc, busy, title: parts.length ? `Cores: ${parts.join('; ')}` : 'Cores: no reading' }
}

// Memory in use (fix 116): what programs hold, from the node's own reading
// (memory_from 'programs', nomad 1.47.1), with the file cache apart. Where
// only Slurm's FreeMem is known (memory_from 'free'), the figure counts the
// file cache: an idle node after a long job reads nearly full. It is "held",
// never "used": drawn pale, and not the figure beside the bar.
export function memoryUse(n) {
  const alloc = known(n?.memory_alloc_percent) ? round(n.memory_alloc_percent) : null
  const pct = known(n?.memory_used_percent) ? round(n.memory_used_percent) : null
  // Only a node's own reading is "in use"; anything else (FreeMem) counts the cache.
  const free = n?.memory_from !== 'programs'
  const used = free ? null : pct
  const held = free ? pct : null
  const cache = known(n?.memory_cache_percent) ? round(n.memory_cache_percent) : null
  const of = Number(n?.memory_gb) > 0 ? ` (of ${round(n.memory_gb)} GB)` : ''
  const parts = []
  if (alloc != null) parts.push(`${alloc}% allocated by Slurm`)
  if (used != null) {
    parts.push(`about ${used}% in use by programs${of}` +
      (cache ? `; ${cache}% more is file cache, given back when a job needs it` : ''))
  }
  if (held != null) parts.push(`about ${held}% held, the file cache counted${of}: not all of it in use`)
  return { alloc, used, held, title: parts.length ? `Memory: ${parts.join('; ')}` : 'Memory: no reading' }
}

// For a node's panel (node_state's latest row: cpus_total, cpus_alloc,
// cpu_alloc_percent, cpu_load, memory_total_mb, memory_alloc_mb,
// memory_alloc_percent, memory_free_mb): the line under its size.
export function coresLine(n) {
  const total = Number(n?.cpus_total) || 0
  const parts = []
  if (known(n?.cpus_alloc) && total) parts.push(`${round(n.cpus_alloc)} allocated`)
  else if (known(n?.cpu_alloc_percent)) parts.push(`${round(n.cpu_alloc_percent)}% allocated`)
  if (known(n?.cpu_load) && total) parts.push(`about ${Math.min(total, round(n.cpu_load))} busy`)
  return parts.length ? parts.join(' · ') : null
}

export function memoryLine(n) {
  const total = Number(n?.memory_total_mb) || 0
  const gb = (mb) => `${round(Number(mb) / 1024)} GB`
  const parts = []
  if (known(n?.memory_alloc_mb) && total) parts.push(`${gb(n.memory_alloc_mb)} allocated`)
  else if (known(n?.memory_alloc_percent)) parts.push(`${round(n.memory_alloc_percent)}% allocated`)
  // The node's own reading (fix 116, nomad 1.47.1): programs, and the cache apart.
  if (known(n?.memory_used_mb)) {
    parts.push(`${gb(n.memory_used_mb)} in use`)
    if (Number(n?.memory_cache_mb) >= 1024) parts.push(`${gb(n.memory_cache_mb)} file cache`)
  } else if (known(n?.memory_free_mb) && total) {
    parts.push(`${gb(Math.max(0, total - Number(n.memory_free_mb)))} held, file cache counted`)
  }
  return parts.length ? parts.join(' · ') : null
}

export const USE_HELP = 'Allocated: what Slurm has handed to jobs; a job holds it whether it uses it or not. ' +
  'In use: what the node is doing. Cores busy from its load average (how many threads want a core; at most all ' +
  'of them). Memory in use: what programs hold, read from the node itself every half hour (its total less ' +
  'what the kernel can make available); the file cache, which the kernel gives back as soon as a job needs it, ' +
  'is apart. Where nomad doesn\'t read the node itself, only Slurm\'s free memory is known, and that counts the ' +
  'file cache as used: shown pale, as held, since an idle node after a long job reads nearly full. For each ' +
  'running job, what it uses comes from Slurm\'s sstat at its site, when the site reads it.'

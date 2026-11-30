// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// What a job asked for, beside the advice for its next one (fix 128): "#SBATCH
// --gres=gpu:3" alone read as what the job had been given.

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

function memory(mb) {
  const n = Number(mb)
  if (n >= 1024) {
    const g = n / 1024
    return `${Number.isInteger(g) ? g : g.toFixed(1).replace(/\.0$/, '')}G`
  }
  return `${Math.round(n)}M`
}

function time(seconds) {
  let s = Math.round(Number(seconds))
  const days = Math.floor(s / 86400)
  s -= days * 86400
  const hh = String(Math.floor(s / 3600)).padStart(2, '0')
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return `${days ? `${days}-` : ''}${hh}:${mm}:${ss}`
}

// The job's own request for this suggestion, in words, or '' when nomad didn't send it.
export function askedWords(sg) {
  if (!sg || typeof sg !== 'object' || sg.current_value == null || Number.isNaN(Number(sg.current_value))) return ''
  const n = Number(sg.current_value)
  if (n <= 0) return ''
  const unit = sg.unit || ''
  if (sg.directive === 'gres' || unit === 'GPUs') return plural(n, 'GPU', 'GPUs')
  if (unit === 'MB' || sg.directive === 'mem') return memory(n)
  if (unit === 'seconds' || sg.directive === 'time') return time(n)
  if (sg.directive === 'ntasks') return plural(n, 'task', 'tasks')
  if (unit === 'cores') return plural(n, 'core', 'cores')
  return `${n}${unit ? ` ${unit}` : ''}`
}

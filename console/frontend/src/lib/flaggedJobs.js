// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The jobs a recommendation was found in (fix 114; nomad 1.47.0), and how
// much each dimension counts in the overall score. nomad sends each card's
// jobs newest first (at most 50), each with what it asked and used for the
// card's dimension; a "Jobs that failed" card, the jobs that failed. Older
// nomad sends neither: the card is as before. No JSX: node --test reads it.

import { jobLink, span } from './jobs.js'

// nomad's defaults ([edu.weights]); an older nomad weighed them all the same.
export const DEFAULT_WEIGHTS = { cpu: 1, memory: 1, gpu: 1, io: 0.5, time: 0.25 }
const NAMES = { cpu: 'CPU', memory: 'memory', gpu: 'GPU', io: 'I/O', time: 'the time limit' }
const AMOUNT = { 1: 'fully', 0.75: 'three quarters', 0.5: 'half', 0.25: 'a quarter', 2: 'twice', 0: 'not at all' }

const list = (xs) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1)

// "CPU, memory and GPU count fully, I/O half and the time limit a quarter"
export function weightWords(weights) {
  const w = weights || {}
  const groups = []
  for (const k of Object.keys(NAMES)) {
    if (w[k] == null) continue
    const g = groups.find((x) => x.v === w[k])
    if (g) g.names.push(NAMES[k])
    else groups.push({ v: w[k], names: [NAMES[k]] })
  }
  if (!groups.length) return ''
  const parts = groups.map((g, i) => {
    const amount = AMOUNT[g.v] ?? `${g.v}×`
    return i === 0 ? `${list(g.names)} ${g.names.length > 1 ? 'count' : 'counts'} ${amount}` : `${list(g.names)} ${amount}`
  })
  return cap(list(parts))
}

// Weights to explain, or null: none from an older nomad, and none ({}) for
// someone with nothing measured.
export const weightsOrNull = (w) => (w && Object.keys(w).length ? w : null)

// A card that counts less than the cores and memory (the time limit, I/O):
// they come after those, in their own shorter section.
export function countsLess(issue) {
  if (!issue || issue.kind === 'verdict' || issue.dimension_key === 'failed') return false
  if (issue.weight != null) return Number(issue.weight) < 1
  return issue.dimension_key === 'time' || issue.dimension_key === 'io'
}

const gb = (mb) => {
  const g = Number(mb) / 1024
  return `${g < 10 ? g.toFixed(1) : Math.round(g)} GB`
}
const cores = (n) => `${n} ${Number(n) === 1 ? 'core' : 'cores'}`
const ENDED = {
  COMPLETED: 'completed', FAILED: 'failed', TIMEOUT: 'reached its time limit',
  OUT_OF_MEMORY: 'ran out of memory', CANCELLED: 'cancelled',
}

// What a job asked and used for the card's dimension, in a few words; its
// own detail when the score says no figures (I/O).
export function useWords(j) {
  if (!j) return ''
  const { asked, used, unit } = j
  if (asked != null && unit === 'cores' && used != null) return `${cores(asked)} asked · about ${Number(used).toFixed(1)} busy`
  if (asked != null && unit === 'MB' && used != null) return `${gb(asked)} asked · ${gb(used)} at most`
  if (asked != null && unit === 'seconds' && used != null) return `${span(asked / 60)} asked · ran ${span(used / 60)}`
  if (asked != null && unit === 'GPUs') {
    return `${asked} ${Number(asked) === 1 ? 'GPU' : 'GPUs'} asked` + (j.busy_pct != null ? ` · ${Math.round(j.busy_pct)}% busy` : '')
  }
  return j.detail || ''
}

// "13 Nov 14:05", as the site wrote it.
export function endedWords(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(text || ''))
  if (!m) return ''
  const month = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+m[2] - 1]
  return `${+m[3]} ${month} ${m[4]}:${m[5]}`
}

// One row of a card's list.
export function jobRow(j, { me, mine } = {}) {
  return {
    id: String(j.job_id),
    link: jobLink({ job_id: j.job_id, site: j.site }, { me, mine }),
    name: j.name || '',
    ended: endedWords(j.ended),
    use: useWords(j),
    outcome: ENDED[j.state] || (j.state ? String(j.state).toLowerCase() : ''),
    score: j.score != null ? Math.round(j.score) : null,
  }
}

export const FIRST = 10          // rows shown before "Show all"

// What a card's list says under its rows: how many there are of how many.
export function listNote(issue, shown) {
  const sent = (issue?.jobs || []).length
  const found = Number(issue?.affected_jobs) || sent
  if (shown < sent) return { more: sent - shown, text: null }
  if (sent < found) return { more: 0, text: `The newest ${sent} of ${found}.` }
  return { more: 0, text: null }
}

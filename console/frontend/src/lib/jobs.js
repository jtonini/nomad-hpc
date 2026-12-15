// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A job in words (fixes 54 and 56): how long it ran or waited, why it waits,
// what it asked for, how it ended; and where its details are. Shared by Home
// and the jobs page (My jobs), so both say the same thing about a job.
// No JSX here: node --test reads it as it is.

export const q = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v != null && v !== '')).toString()
// A job's details: on the jobs page with it picked (fix 56), the details on
// the right as when it is picked there. One's own on My jobs (mine: true).
export const jobLink = (j, { me, mine } = {}) =>
  `/edu/explain?${q({ user_name: mine && me ? me : null, job: j.job_id, site: j.site, submit: j.submit_time })}`

// The server says which are running (nomad's states); this is for an older one.
export const RUNNING = new Set(['RUNNING', 'COMPLETING', 'CONFIGURING', 'SUSPENDED'])
export const isRunning = (j) => (j.running != null ? Boolean(j.running) : RUNNING.has(j.state))

export function parse(t) {
  if (!t) return null
  const d = new Date(String(t).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? null : d
}

// 95 -> "1 h 35 m"; 3 -> "3 m"; 4000 -> "2 d 18 h"
export function span(minutes) {
  if (minutes == null || !Number.isFinite(minutes)) return null
  const m = Math.max(0, Math.round(minutes))
  if (m < 60) return `${m} m`
  const h = Math.floor(m / 60)
  if (h < 48) return `${h} h${m % 60 ? ` ${m % 60} m` : ''}`
  return `${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ''}`
}
export const ago = (t, now = new Date()) => {
  const d = parse(t)
  return d ? span((now - d) / 60000) : null
}

// Slurm's reason for a waiting job, in words.
export function waitWords(reason) {
  const r = String(reason || '')
  if (!r || r === 'None') return null
  if (r.startsWith('Priority')) return 'others are ahead in the queue'
  if (r.startsWith('Resources')) return 'waiting for cores, memory or GPUs to free up'
  if (r.startsWith('DependencyNeverSatisfied')) return 'the job it waits for ended in a way that never lets it start'
  if (r.startsWith('Dependency')) return 'waiting for another job to finish'
  if (r.startsWith('BeginTime')) return 'set to start later'
  if (r.startsWith('JobHeldUser')) return 'held by you'
  if (r.startsWith('JobHeldAdmin')) return 'held by an administrator'
  if (r.startsWith('ReqNodeNotAvail')) return 'the nodes it asked for are not available'
  if (r.startsWith('PartitionDown') || r.startsWith('Nodes required for job are DOWN')) return "its partition's nodes are down"
  if (/^(QOS|Assoc)/.test(r) || /Limit/.test(r)) return 'held by a limit on what you may run at once'
  return r
}

// What a job asked for: "16 cores · 32 GB · 1 GPU".
export function asked(j) {
  const bits = []
  if (j.req_cpus) bits.push(`${j.req_cpus} core${j.req_cpus === 1 ? '' : 's'}`)
  if (j.req_mem_mb) bits.push(`${Math.round(j.req_mem_mb / 1024 * 10) / 10} GB`)
  if (j.req_gpus) bits.push(`${j.req_gpus} GPU${j.req_gpus === 1 ? '' : 's'}`)
  return bits.join(' · ')
}

// The nodes a running job is on (fix 140), as Slurm lists them ("cn[55-56]"); none while it waits.
export function nodesOf(j) {
  if (!isRunning(j)) return ''
  const n = String(j.node_list || '').trim()
  return !n || n.startsWith('(') || /^none/i.test(n) ? '' : n
}

export function timeNow(j, now = new Date()) {
  if (isRunning(j)) {
    const ran = ago(j.start_time, now)
    const limit = j.req_time_seconds ? span(j.req_time_seconds / 60) : null
    if (!ran) return limit ? `time limit ${limit}` : ''
    return limit ? `ran ${ran} of ${limit}` : `ran ${ran} (no time limit)`
  }
  const waited = ago(j.submit_time, now)
  const why = waitWords(j.pending_reason)
  return [waited ? `waiting ${waited}` : 'waiting', why].filter(Boolean).join(': ')
}

// How a job ended, in words, and its chip's colour.
export function outcome(j) {
  const s = String(j.state || '').split(' ')[0]
  const fr = Number(j.failure_reason)
  if (s === 'OUT_OF_MEMORY' || fr === 4) return { word: 'Ran out of memory', tone: 'bad' }
  if (s === 'TIMEOUT' || fr === 1) return { word: 'Hit its time limit', tone: 'late' }
  if (s === 'NODE_FAIL' || fr === 6) return { word: 'Node failed', tone: 'bad' }
  if (s === 'COMPLETED') return { word: 'Finished', tone: 'ok' }
  if (s === 'FAILED') return { word: 'Failed', tone: 'bad' }
  if (s === 'CANCELLED') return { word: 'Cancelled', tone: 'ok' }
  if (s === 'PREEMPTED') return { word: 'Preempted', tone: 'late' }
  if (s === 'UNKNOWN') return { word: 'Ended, outcome unknown', tone: 'ok' }
  return { word: s ? s[0] + s.slice(1).toLowerCase().replace(/_/g, ' ') : 'Ended', tone: 'ok' }
}

// A job's end state as a chart's legend says it: short, plain words, not
// Slurm's names (OUT_OF_MEMORY); and its colour, the same on every chart.
const END_WORDS = {
  COMPLETED: 'Finished', FAILED: 'Failed', TIMEOUT: 'Time limit', OUT_OF_MEMORY: 'Out of memory',
  CANCELLED: 'Cancelled', NODE_FAIL: 'Node failure', PREEMPTED: 'Preempted', BOOT_FAIL: 'Boot failure',
}
export function endWord(state) {
  const s = String(state || '').split(' ')[0]
  return END_WORDS[s] || (s ? s[0] + s.slice(1).toLowerCase().replace(/_/g, ' ') : 'Ended')
}
// Any job state in a table's cell (1.83.0): running and waiting as the
// pages say them, an end as endWord; Slurm's name goes in the cell's tip.
const NOW_WORDS = {
  RUNNING: 'Running', PENDING: 'Waiting', SUSPENDED: 'Suspended', COMPLETING: 'Finishing',
  CONFIGURING: 'Starting', REQUEUED: 'Requeued', STOPPED: 'Stopped',
}
export function stateWord(state) {
  const s = String(state || '').split(' ')[0].toUpperCase()
  return NOW_WORDS[s] || endWord(s)
}
export const STATE_COLORS = {
  COMPLETED: '#22c55e',
  FAILED: '#ef4444',
  CANCELLED: '#f59e0b',
  TIMEOUT: '#f97316',
  OUT_OF_MEMORY: '#e879f9',
  NODE_FAIL: '#ec4899',
}

export function endedWhat(j) {
  const o = outcome(j).word
  const peak = j.peak_memory_gb
  const askedGb = j.req_mem_mb ? j.req_mem_mb / 1024 : null
  if (o === 'Ran out of memory' && askedGb) return `It needed more than the ${Math.round(askedGb)} GB it asked for.`
  if (o === 'Hit its time limit' && j.req_time_seconds) return `Stopped at its ${span(j.req_time_seconds / 60)} limit.`
  if (o === 'Failed') return `The program stopped with an error${j.exit_code ? ` (exit code ${j.exit_code})` : ''}: its error file says why.`
  if (peak != null && askedGb) {
    return `Memory: peak ${Math.round(peak * 10) / 10} of the ${Math.round(askedGb)} GB asked.`
  }
  if (j.runtime_seconds) return `Ran ${span(j.runtime_seconds / 60)}.`
  return ''
}

export const PAUSED = new Set(['SUSPENDED', 'STOPPED'])
export const FINISHING = new Set(['COMPLETING', 'STAGE_OUT'])

// What a running job is doing, in a sentence: its time against its limit,
// or, paused or finishing, what that means instead.
export function runWords(st, ranMin, limit, left) {
  const since = ranMin != null ? `it started ${span(ranMin)} ago` : null
  if (st === 'SUSPENDED') {
    return `Suspended${since ? `; ${since}` : ''}. Slurm doesn't count the time it is suspended against its ${limit != null ? `${span(limit)} ` : ''}limit.`
  }
  if (st === 'STOPPED') return `Stopped: its programs are paused${since ? `; ${since}` : ''}.`
  if (FINISHING.has(st)) return `Finishing: its programs have ended and Slurm is cleaning up${since ? `; ${since}` : ''}.`
  if (st === 'CONFIGURING') return `Starting: its nodes are being made ready${limit != null ? `; it has a ${span(limit)} limit` : ''}.`
  const lead = st === 'RESIZING' ? 'Changing size. ' : st === 'SIGNALING' ? 'Being sent a signal. ' : ''
  if (ranMin == null) return `${lead}Running${limit != null ? `, with a ${span(limit)} limit.` : ' (no time limit).'}`
  if (limit == null) return `${lead}Running for ${span(ranMin)} (no time limit).`
  return `${lead}Running for ${span(ranMin)} of its ${span(limit)} limit` +
    (left > 0 ? `: about ${span(left)} left.` : ': past its limit, so it has most likely ended since.')
}

// Whether Explain's analysis is of this job: Explain picks by number and
// site, and an older nomad may take another job of that number (Slurm gives
// numbers out again). nomad 1.17.3 says which job it scored (its id and
// submit time); before, its user, state and partition must agree.
export function sameJob(scored, j) {
  const word = (s) => String(s || '').split(' ')[0]
  if (scored.job_id != null && j.job_id != null && String(scored.job_id) !== String(j.job_id)) return false
  if (scored.submit_time != null && j.submit_time != null) return scored.submit_time === j.submit_time
  return scored.user === j.user_name && word(scored.state) === word(j.state) &&
    (scored.partition == null || j.partition == null || scored.partition === j.partition)
}

// The Slurm number of a job id: nomad keeps the older job of a number given
// out again as NUMBER@SUBMIT-TIME (and NUMBER~2), so the number is what
// precedes those (fix 56).
export const jobNumber = (id) => String(id ?? '').split(/[@~]/)[0]
export const isEarlier = (id) => /[@~]/.test(String(id ?? ''))

// Ended jobs one after another that are runs of one job ending the same way
// (one name, one cluster, one outcome), as one group each: a list of six
// that are one job's six failed runs reads as one line (the page rules).
// A job without a name is a group of its own.
export const sameRun = (a, b) => Boolean(a?.job_name) && a.job_name === b?.job_name &&
  (a.site ?? null) === (b.site ?? null) && outcome(a).word === outcome(b).word
export function groupEnded(jobs) {
  const out = []
  for (const j of jobs || []) {
    const last = out[out.length - 1]
    if (last && sameRun(last[0], j)) last.push(j)
    else out.push([j])
  }
  return out
}

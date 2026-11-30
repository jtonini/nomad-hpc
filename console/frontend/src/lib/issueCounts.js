// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// How many jobs a recommendation rests on (fix 111; nomad 1.45.0). Advice
// about size comes only from jobs whose use says what they need: a job that
// failed early used little because it never reached its work. Each card says
// how many it was worked out from and how many were left out; a "Jobs that
// failed" card says how many failed. Older nomad sends no counts: the line
// is as before. Pure, so tested.

const FROM = {
  cpu: 'that completed',
  gpu: 'that completed',
  memory: 'that completed or ran out of memory',
  time: 'that completed or reached their time limit',
}

const jobs = (n) => `${n} ${n === 1 ? 'job' : 'jobs'}`

export function isFailedCard(issue) {
  return issue?.dimension_key === 'failed'
}

// What the flagged jobs did, said for the way they point (fix 114; nomad sends
// direction and other_direction_jobs): "asked for much more time than they ran"
// in place of "jobs that completed or reached their time limit", which at a
// user meeting read as if completing were the fault.
const DID = {
  cpu: { lower: 'left most of the cores they asked for idle', raise: 'used more cores than they asked for' },
  gpu: { lower: 'left the GPUs they asked for mostly idle', raise: 'kept their GPUs busier than asked' },
  memory: { lower: 'used much less memory than they asked for', raise: 'ran out of memory or came close' },
  time: { lower: 'asked for much more time than they ran', raise: 'reached their time limit or came close' },
}

// {main, left, said}: "3 of 4 jobs that completed" and "2 that didn't finish aren't counted";
// said: main already says what the jobs did (no "flagged for this" after it).
export function issueCounts(issue) {
  const a = Number(issue?.affected_jobs) || 0
  const t = Number(issue?.total_applicable) || 0
  const did = DID[issue?.dimension_key]
  if (did && (issue?.direction === 'lower' || issue?.direction === 'raise')) {
    const other = Number(issue.other_direction_jobs) || 0
    const back = issue.direction === 'lower' ? 'raise' : 'lower'
    const failed = Number(issue?.failed_jobs) || 0
    const notes = []
    const one = (n, words) => (n === 1 ? words.replace(/\bthey\b/g, 'it').replace(/\btheir\b/g, 'its') : words)
    if (other) notes.push(`${other} ${one(other, did[back])}`)
    if (failed && FROM[issue.dimension_key]) {
      notes.push(failed === 1 ? "1 that didn't finish isn't counted" : `${failed} that didn't finish aren't counted`)
    }
    return {
      main: `${a - other} of ${jobs(t)} ${one(a - other, did[issue.direction])}`,
      left: notes.length ? notes.join(' · ') : null,
      said: true,
    }
  }
  if (isFailedCard(issue)) {
    const done = Number(issue.completed_jobs) || 0
    return {
      main: `${a} of ${jobs(t)} failed`,
      left: done ? `${done} completed` : null,
    }
  }
  const failed = Number(issue?.failed_jobs) || 0
  const from = FROM[issue?.dimension_key]
  if (!from || issue?.failed_jobs == null || !failed) {
    return { main: `${a} of ${jobs(t)}`, left: null }
  }
  return {
    main: `${a} of ${t} ${t === 1 ? 'job' : 'jobs'} ${from}`,
    left: failed === 1 ? "1 that didn't finish isn't counted" : `${failed} that didn't finish aren't counted`,
  }
}

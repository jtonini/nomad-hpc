// node --test src/lib/flaggedJobs.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { DEFAULT_WEIGHTS, countsLess, endedWords, jobRow, listNote, useWords, weightWords } from './flaggedJobs.js'

test('the weights in words', () => {
  assert.equal(weightWords(DEFAULT_WEIGHTS), 'CPU, memory and GPU count fully, I/O half and the time limit a quarter')
  assert.equal(weightWords({ cpu: 1, memory: 1, gpu: 1, io: 1, time: 1 }),
    'CPU, memory, GPU, I/O and the time limit count fully')
  assert.equal(weightWords({ cpu: 2, memory: 1, time: 0 }), 'CPU counts twice, memory fully and the time limit not at all')
  assert.equal(weightWords({ cpu: 1, time: 0.3 }), 'CPU counts fully and the time limit 0.3×')
  assert.equal(weightWords(null), '')
})

test('the time limit and I/O count less; failed cards and verdicts never', () => {
  assert.equal(countsLess({ dimension_key: 'time', weight: 0.25 }), true)
  assert.equal(countsLess({ dimension_key: 'time', weight: 1 }), false)          // a site that weighs it fully
  assert.equal(countsLess({ dimension_key: 'cpu', weight: 1 }), false)
  assert.equal(countsLess({ dimension_key: 'io' }), true)                         // an older nomad: by name
  assert.equal(countsLess({ dimension_key: 'failed', weight: 1 }), false)
  assert.equal(countsLess({ kind: 'verdict', dimension_key: 'cluster_promotion' }), false)
})

test('what a job asked and used, per dimension', () => {
  assert.equal(useWords({ asked: 52, used: 1.04, unit: 'cores' }), '52 cores asked · about 1.0 busy')
  assert.equal(useWords({ asked: 358400, used: 3072, unit: 'MB' }), '350 GB asked · 3.0 GB at most')
  assert.equal(useWords({ asked: 1036800, used: 3600, unit: 'seconds' }), '12 d asked · ran 1 h')
  assert.equal(useWords({ asked: 1, unit: 'GPUs', busy_pct: 12.4 }), '1 GPU asked · 12% busy')
  assert.equal(useWords({ detail: 'Most of its I/O went to shared storage.' }), 'Most of its I/O went to shared storage.')
})

test('a row links to the job and says how it ended', () => {
  const r = jobRow({ job_id: '9000', site: 'hpc1', name: 'align_9000', ended: '2026-11-13T09:05:00',
    state: 'TIMEOUT', score: 18.6, asked: 52, used: 1, unit: 'cores' })
  assert.equal(r.link, '/edu/explain?job=9000&site=hpc1')
  assert.equal(r.ended, '13 Nov 09:05')
  assert.equal(r.outcome, 'reached its time limit')
  assert.equal(r.score, 19)
  assert.equal(jobRow({ job_id: 7, site: 'hpc0' }, { me: 'kim', mine: true }).link,
    '/edu/explain?user_name=kim&job=7&site=hpc0')
  assert.equal(endedWords(null), '')
})

test('the note under a list', () => {
  const jobs = Array.from({ length: 50 }, (_, i) => ({ job_id: i }))
  assert.deepEqual(listNote({ jobs, affected_jobs: 73 }, 10), { more: 40, text: null })
  assert.deepEqual(listNote({ jobs, affected_jobs: 73 }, 50), { more: 0, text: 'The newest 50 of 73.' })
  assert.deepEqual(listNote({ jobs: jobs.slice(0, 3), affected_jobs: 3 }, 3), { more: 0, text: null })
})

test('a count says what the flagged jobs did, the way they point (fix 114)', async () => {
  const { issueCounts } = await import('./issueCounts.js')
  const time = { dimension_key: 'time', direction: 'lower', affected_jobs: 14, total_applicable: 14, failed_jobs: 3,
    other_direction_jobs: 0 }
  assert.deepEqual(issueCounts(time), { main: '14 of 14 jobs asked for much more time than they ran',
    left: "3 that didn't finish aren't counted", said: true })
  const mixed = { ...time, affected_jobs: 12, other_direction_jobs: 2, failed_jobs: 0 }
  assert.deepEqual(issueCounts(mixed), { main: '10 of 14 jobs asked for much more time than they ran',
    left: '2 reached their time limit or came close', said: true })
  assert.equal(issueCounts({ dimension_key: 'memory', direction: 'raise', affected_jobs: 2, total_applicable: 5 }).main,
    '2 of 5 jobs ran out of memory or came close')
  assert.equal(issueCounts({ dimension_key: 'cpu', direction: 'lower', affected_jobs: 1, total_applicable: 1 }).main,
    '1 of 1 job left most of the cores it asked for idle')
  // no direction (I/O, an older nomad): as before
  assert.equal(issueCounts({ dimension_key: 'io', affected_jobs: 3, total_applicable: 4 }).said, undefined)
})

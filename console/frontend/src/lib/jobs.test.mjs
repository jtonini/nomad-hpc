// node --test src/lib/jobs.test.mjs
// A job in words, and where its details are (fixes 54 and 56).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { jobLink, waitWords, timeNow, outcome, asked, span, isRunning, groupEnded, sameRun, endWord } from './jobs.js'

test("a job's details are on the jobs page with it picked; one's own on My jobs", () => {
  assert.equal(jobLink({ job_id: '48230', site: 'alpha' }, { me: 'stu01', mine: true }),
    '/edu/explain?user_name=stu01&job=48230&site=alpha')
  assert.equal(jobLink({ job_id: '5009', site: 'c1' }, { me: 'pi', mine: false }), '/edu/explain?job=5009&site=c1')
  assert.equal(jobLink({ job_id: '7', site: null }), '/edu/explain?job=7')
  // The submit time names one job of a number used again.
  assert.equal(jobLink({ job_id: '6100', site: 'c1', submit_time: '2026-10-01T09:00:00' }),
    '/edu/explain?job=6100&site=c1&submit=2026-10-01T09%3A00%3A00')
})

test('why a job waits, in words', () => {
  assert.equal(waitWords('Priority'), 'others are ahead in the queue')
  assert.equal(waitWords('Resources'), 'waiting for cores, memory or GPUs to free up')
  assert.equal(waitWords('DependencyNeverSatisfied'), 'the job it waits for ended in a way that never lets it start')
  assert.equal(waitWords('Dependency'), 'waiting for another job to finish')
  assert.equal(waitWords('QOSMaxJobsPerUserLimit'), 'held by a limit on what you may run at once')
  assert.equal(waitWords('None'), null)
  assert.equal(waitWords(''), null)
})

test('time now, asked for, and how it ended', () => {
  const now = new Date('2026-10-26T12:00:00')
  assert.equal(timeNow({ state: 'RUNNING', running: true, start_time: '2026-10-26T10:30:00', req_time_seconds: 14400 }, now),
    'ran 1 h 30 m of 4 h')
  assert.equal(timeNow({ state: 'RUNNING', start_time: '2026-10-26T11:00:00' }, now), 'ran 1 h (no time limit)')
  assert.equal(timeNow({ state: 'PENDING', submit_time: '2026-10-26T11:35:00', pending_reason: 'Priority' }, now),
    'waiting 25 m: others are ahead in the queue')
  assert.equal(asked({ req_cpus: 1, req_mem_mb: 4096, req_gpus: 2 }), '1 core · 4 GB · 2 GPUs')
  assert.equal(outcome({ state: 'OUT_OF_MEMORY' }).word, 'Ran out of memory')
  assert.equal(outcome({ state: 'CANCELLED by 1234' }).word, 'Cancelled')
  assert.equal(outcome({ state: 'COMPLETED', failure_reason: 1 }).word, 'Hit its time limit')
  assert.equal(span(4000), '2 d 18 h')
  assert.equal(isRunning({ state: 'RESIZING', running: true }), true)
  assert.equal(isRunning({ state: 'PENDING' }), false)
})

test('a running job in words: paused, finishing, no start time', async () => {
  const { runWords, sameJob } = await import('./jobs.js')
  assert.equal(runWords('RUNNING', 90, 240, 150), 'Running for 1 h 30 m of its 4 h limit: about 2 h 30 m left.')
  assert.equal(runWords('RUNNING', 300, 240, -60), 'Running for 5 h of its 4 h limit: past its limit, so it has most likely ended since.')
  assert.equal(runWords('RUNNING', null, 240, null), 'Running, with a 4 h limit.')
  assert.equal(runWords('RUNNING', 60, null, null), 'Running for 1 h (no time limit).')
  assert.match(runWords('SUSPENDED', 120, 240, 120), /^Suspended; it started 2 h ago\. Slurm doesn't count/)
  assert.doesNotMatch(runWords('COMPLETING', 120, 240, 10), /left/)
  // Explain's analysis is this job's only if it names this one.
  const j = { job_id: '6100', user_name: 'a', state: 'COMPLETED', partition: 'p', submit_time: 't1' }
  assert.equal(sameJob({ job_id: '6100', user: 'a', state: 'COMPLETED', submit_time: 't1' }, j), true)
  assert.equal(sameJob({ job_id: '6100', user: 'a', state: 'COMPLETED', submit_time: 't0' }, j), false)
  assert.equal(sameJob({ job_id: '6100', user: 'a', state: 'COMPLETED', partition: 'p' }, j), true)     // older nomad
  assert.equal(sameJob({ job_id: '6100', user: 'a', state: 'COMPLETED', partition: 'q' }, j), false)
  assert.equal(sameJob({ job_id: '6100', user: 'b', state: 'COMPLETED' }, j), false)
})

test("a renamed job's number", async () => {
  const { jobNumber, isEarlier } = await import('./jobs.js')
  assert.equal(jobNumber('40019@2026-09-24T08:00:00~2'), '40019')
  assert.equal(jobNumber('4711_3'), '4711_3')
  assert.equal(isEarlier('40019@unknown'), true)
  assert.equal(isEarlier('40019'), false)
})

test('runs of one job ending the same way, one after another, are one group', () => {
  const run = (id, name, state, site = 'hpc1') => ({ job_id: id, job_name: name, state, site })
  const jobs = [run(9, 'fold', 'OUT_OF_MEMORY'), run(8, 'fold', 'OUT_OF_MEMORY'), run(7, 'fold', 'OUT_OF_MEMORY'),
    run(6, 'fold', 'COMPLETED'), run(5, 'fold', 'OUT_OF_MEMORY', 'hpc2'), run(4, null, 'FAILED'), run(3, null, 'FAILED'),
    run(2, 'fold', 'OUT_OF_MEMORY')]
  assert.deepEqual(groupEnded(jobs).map((g) => g.map((j) => j.job_id)), [[9, 8, 7], [6], [5], [4], [3], [2]])
  assert.deepEqual(groupEnded([]), [])
  assert.deepEqual(groupEnded(null), [])
  // The same outcome in other words (Slurm's failure reason) is the same way.
  assert.equal(sameRun(run(1, 'a', 'OUT_OF_MEMORY'), { ...run(2, 'a', 'FAILED'), failure_reason: 4 }), true)
})

test('a legend names end states in plain words, and unknown ones readably', () => {
  assert.equal(endWord('OUT_OF_MEMORY'), 'Out of memory')
  assert.equal(endWord('CANCELLED by 1234'), 'Cancelled')
  assert.equal(endWord('COMPLETED'), 'Finished')
  assert.equal(endWord('DEADLINE'), 'Deadline')
  assert.equal(endWord(''), 'Ended')
})

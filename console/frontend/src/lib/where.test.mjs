import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fastestFirst, startGroup } from './where.js'

const row = (partition, o = {}) => ({ partition, allowed: true, soon: false, start: null, later: false,
  error: null, usual_wait_s: null, recommended: false, ...o })

test('fastest first: now, then by the time Slurm gave, then later, then unknown; not allowed last (fix 80)', () => {
  // in the site's order, as nomad gives them
  const rows = [
    row('young1', { start: '2026-11-03T15:00:00' }),
    row('basic', { start: '2026-11-03T13:00:00' }),
    row('morgan', { soon: true, start: '2026-11-03T12:00:05', usual_wait_s: 900 }),
    row('sci', { soon: true, start: '2026-11-03T12:00:05', usual_wait_s: 60 }),
    row('nolimit', { start: '2027-10-01T00:00:00', later: true }),
    row('broken', { error: 'sbatch timed out', allowed: false }),
    row('quiet'),
    row('bigmem', { soon: true, allowed: false }),
    row('medium', { start: '2026-11-03T12:30:00' }),
  ]
  assert.deepEqual(fastestFirst(rows).map((r) => r.partition),
    ['sci', 'morgan', 'medium', 'basic', 'young1', 'nolimit', 'quiet', 'bigmem', 'broken'])
  assert.equal(rows[0].partition, 'young1')                     // the rows themselves aren't reordered
})

test("ties: nomad's pick, then the shorter usual wait, then the site's order", () => {
  const rows = [
    row('a', { soon: true }),
    row('b', { soon: true, usual_wait_s: 30 }),
    row('c', { soon: true, recommended: true, usual_wait_s: 600 }),
    row('d', { soon: true }),
    row('e', { start: '2026-11-03T13:00:00', usual_wait_s: 10 }),
    row('f', { start: '2026-11-03T13:00:00', usual_wait_s: 5 }),
  ]
  assert.deepEqual(fastestFirst(rows).map((r) => r.partition), ['c', 'b', 'a', 'd', 'f', 'e'])
  assert.deepEqual(fastestFirst(undefined), [])
})

test('what counts as known', () => {
  assert.equal(startGroup(row('x', { soon: true })), 0)
  assert.equal(startGroup(row('x', { start: '2026-11-03T13:00:00' })), 1)
  assert.equal(startGroup(row('x', { start: '2027-11-03T13:00:00', later: true })), 2)
  assert.equal(startGroup(row('x', { start: 'Unknown' })), 3)       // Slurm's own word for it
  assert.equal(startGroup(row('x', { soon: true, error: 'no answer' })), 3)
})

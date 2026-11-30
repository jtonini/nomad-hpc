import { test } from 'node:test'
import assert from 'node:assert/strict'
import { clustersInOrder, segments, splitClusters, trendPoints, whoOf } from './share.js'

const sum = (xs) => xs.reduce((a, s) => a + s.pct, 0)

test('a bar of capacity: the lab, everyone else, idle (fix 83)', () => {
  const s = segments({ capacity_core_hours: 1000, lab_core_hours: 200, others_core_hours: 300 })
  assert.deepEqual(s.map((x) => x.key), ['lab', 'others', 'idle'])
  assert.equal(s[0].pct, 20)
  assert.equal(s[1].pct, 30)
  assert.ok(Math.abs(s[2].pct - 50) < 1e-9)
})

test('a partner lab on a shared condo is its own part', () => {
  const s = segments({ capacity_core_hours: 100, lab_core_hours: 10, others_core_hours: 30, partners_core_hours: 20 })
  assert.deepEqual(s.map((x) => [x.key, Math.round(x.pct)]), [['lab', 10], ['partners', 20], ['others', 10], ['idle', 60]])
})

test("days of others left out: no idle, the rest not shown", () => {
  const s = segments({ capacity_core_hours: 100, lab_core_hours: 25, others_core_hours: 10, others_left_out_days: 2,
    idle_pct: null })
  assert.deepEqual(s.map((x) => [x.key, Math.round(x.pct)]), [['lab', 25], ['others', 10], ['rest', 65]])
})

test('more recorded than the nodes were in service: scaled to fit, no idle', () => {
  const s = segments({ capacity_core_hours: 100, lab_core_hours: 80, others_core_hours: 80 })
  assert.ok(Math.abs(sum(s) - 100) < 1e-9)
  assert.ok(!s.some((x) => x.key === 'idle'))
})

test('no capacity: no bar', () => {
  assert.deepEqual(segments({ capacity_core_hours: 0, lab_core_hours: 5 }), [])
  assert.deepEqual(segments(null), [])
})

test('the lab is "Your lab" to its PI only', () => {
  assert.equal(whoOf({ as: 'pi' }), 'Your lab')
  assert.equal(whoOf({ as: 'assistant' }), 'The lab')
  assert.equal(whoOf({}), 'The lab')
})

test('clusters the lab ran on first, then by name; trend points', () => {
  const c = clustersInOrder([{ label: 'b', total: { lab_core_hours: 0 } }, { label: 'a', total: { lab_core_hours: 0 } },
    { label: 'z', total: { lab_core_hours: 9 } }])
  assert.deepEqual(c.map((x) => x.label), ['z', 'a', 'b'])
  const p = trendPoints([{ from: '2026-09-01T00:00:00', lab_core_hours: 3, others_core_hours: null, capacity_core_hours: 10 }])
  assert.equal(p[0].lab, 3)
  assert.equal(p[0].others, null)
  assert.equal(p[0].capacity, 10)
})

test("with a condo of its own, the trend is the lab on it and elsewhere against its capacity", () => {
  const p = trendPoints([{ from: '2026-09-01T00:00:00', lab_core_hours: 10, lab_own_core_hours: 4, own_capacity_core_hours: 6,
    others_core_hours: 3, capacity_core_hours: 100, days: 1 }])
  assert.equal(p[0].labOwn, 4)
  assert.equal(p[0].labElsewhere, 6)
  assert.equal(p[0].ownCapacity, 6)
  // a week as its average day; a shorter last step likewise
  const w = trendPoints([{ from: '2026-09-01T00:00:00', lab_core_hours: 70, capacity_core_hours: 700, days: 7 },
    { from: '2026-09-08T00:00:00', lab_core_hours: 30, capacity_core_hours: 300, days: 3 }])
  assert.deepEqual(w.map((x) => [x.lab, x.capacity]), [[10, 100], [10, 100]])
  const q = trendPoints([{ from: '2026-09-01T00:00:00', lab_core_hours: 10, lab_own_core_hours: null, own_capacity_core_hours: null }])
  assert.equal(q[0].labOwn, null)
  assert.equal(q[0].labElsewhere, null)
})

test('the clusters it used, and those it did not (fix 84)', () => {
  const { used, unused } = splitClusters([
    { label: 'hpc2', total: { lab_core_hours: 0 }, waits: { lab: { jobs: 0 } } },
    { label: 'hpc1', total: { lab_core_hours: 9 }, waits: { lab: { jobs: 0 } } },
    { label: 'queue only', total: { lab_core_hours: 0 }, waits: { lab: { jobs: 2 } } },
  ])
  assert.deepEqual(used.map((c) => c.label), ['hpc1', 'queue only'])
  assert.deepEqual(unused.map((c) => c.label), ['hpc2'])
})

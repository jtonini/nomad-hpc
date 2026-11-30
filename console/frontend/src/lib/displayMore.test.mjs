import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  at, dayBands, dayName, dayOf, jobWords, moreQuery, nodeLabel, nodeNowWords, nodeTitle, partitionTitle,
  partitionWeek, smooth, spanText, specWords, timeChart, warmWords, workWords,
} from './displayMore.js'

const NODE = {
  what: 'node', site: 'hpc1', i: 11, n: 30, name: null, kind: 'gpu', cores: 40, memory_gb: 384, gpus: 4,
  gpu_model: 'A100', now: { in_use: 28, out: false, level: 3 }, busy_pct: 63, core_hours: 605,
  warmest: { at: '2026-11-12T15:00:00', c: 74 }, warmest_gpu: null, spans: [],
  jobs: { started: 14, ended: 11, running: 3 },
}

test('a node, in words (fix 103)', () => {
  assert.equal(nodeTitle(NODE), 'A GPU node')
  assert.equal(nodeTitle({ kind: 'lab' }), "One of a lab's own nodes")
  assert.equal(nodeLabel(NODE), 'node 12 of 30')
  assert.equal(nodeLabel({ ...NODE, name: 'cn12' }), 'cn12')
  assert.equal(specWords(NODE), '40 cores · 384 GB of memory · 4 A100 GPUs')
  assert.equal(nodeNowWords(NODE), '28 of its 40 cores running jobs now')
  assert.equal(nodeNowWords({ ...NODE, now: { out: true } }), 'Out of service now')
  assert.match(workWords(NODE), /63% of the time it was in service: 605 core-hours, what a 4-core laptop would need 6 days/)
  assert.equal(jobWords(NODE.jobs), '14 jobs started here and 11 ended; 3 running now.')
  assert.match(jobWords({ few: true }), /^A few people's jobs/)
  assert.equal(jobWords({ few: false }), 'No jobs ran here in the last 24 hours.')
  assert.equal(warmWords(NODE), 'Its warmest, 74 °C inside, at 3 PM.')
})

test('times and spans', () => {
  assert.equal(at('2026-11-12T00:40:00'), '12:40 AM')
  assert.equal(at('2026-11-12T12:00:00'), '12 PM')
  assert.equal(dayName('2026-11-10'), 'Tuesday, November 10')
  assert.equal(spanText({ what: 'down', from: '2026-11-12T02:10', until: '2026-11-12T05:40' }), 'Down from 2:10 AM to 5:40 AM')
  assert.equal(spanText({ what: 'not reporting', from: '2026-11-12T16:00', until: null }), 'Not reporting since 4 PM')
  assert.equal(moreQuery({ what: 'node', site: 'hpc1', i: 0, n: 6, labs: false }), '/api/display/more?what=node&site=hpc1&i=0&n=6')
  assert.equal(moreQuery({ what: 'partition', site: 'hpc1', labs: true }), '/api/display/more?what=partition&site=hpc1&labs=1')
})

test('a partition, in words', () => {
  const d = { name: 'basic', labs: null, nodes: 13, cores: 416, in_use: 0, gpus: 0, out: 0,
    week: { jobs: 1234, people: 23, wait_median: 2, wait_p90: 40, run_median: 47 } }
  assert.equal(partitionTitle(d), 'basic')
  assert.equal(partitionTitle({ labs: 8 }), 'Lab nodes (8 labs)')
  assert.deepEqual(partitionWeek(d), ['1,234 jobs ended here this week, from 23 people.',
    'Half started within 2 min; 9 in 10 within 40 min.', 'A typical job ran 47 min.'])
  assert.match(partitionWeek({ week: { few: true } })[0], /^Too few people/)
  assert.match(partitionWeek({ ...d, week: { ...d.week, wait_median: 0.2, wait_p90: 0.5 } })[1], /^Most started within a minute\.$/)
})

test('a day of the week, and where its band is', () => {
  const hours = []
  for (let d = 9; d <= 10; d += 1) for (let h = 0; h < 24; h += 1) hours.push({ hour: `2026-11-${String(d).padStart(2, '0')}T${String(h).padStart(2, '0')}:00`, cores: h * 10 })
  const week = { hours, days: [{ date: '2026-11-10', finished: 50, core_hours: 900, gpu_hours: 3, clusters: [{ name: 'hpc1', pct: 100 }] }] }
  const d = dayOf(week, '2026-11-10')
  assert.equal(d.hours.length, 24)
  assert.equal(d.busiest.cores, 230)
  assert.equal(d.finished, 50)
  assert.equal(dayOf(week, '2026-11-09').finished, 0)
  const bands = dayBands(week, 0, 470)
  assert.equal(bands.length, 2)
  assert.equal(bands[0].date, '2026-11-09')
  assert.ok(Math.abs(bands[0].to - bands[1].from) < 1e-9 && bands[1].to === 470)
})

test('a chart over the day: gaps break the line, spans are bands', () => {
  const pts = [['2026-11-12T00:00', 10], ['2026-11-12T00:05', 20], ['2026-11-12T06:00', 50], ['2026-11-12T06:05', 60]]
  const c = timeChart(pts, { x0: 0, x1: 240, y0: 100, y1: 0 },
    { since: '2026-11-12T00:00', until: '2026-11-13T00:00', top: 100, spans: [{ what: 'down', from: '2026-11-12T12:00', until: '2026-11-12T18:00' }] })
  assert.equal(c.line.split('M').length - 1, 2)           // two runs: the six hours between are a gap
  assert.deepEqual(c.bands.map((b) => [b.x, b.w]), [[120, 60]])
  assert.deepEqual(c.ticks.map((t) => t.text), ['6 AM', '12 PM', '6 PM', '12 AM'])
})

test("GPUs' readings, averaged over half hours (fix 105)", () => {
  const pts = [['2026-11-12T10:00', 0], ['2026-11-12T10:05', 100], ['2026-11-12T10:10', 50], ['2026-11-12T10:35', 20],
    ['2026-11-12T12:05', 80], ['2026-11-12T12:10', null]]
  assert.deepEqual(smooth(pts, 30), [['2026-11-12T10:15', 50], ['2026-11-12T10:45', 20], ['2026-11-12T12:15', 80]])
  assert.deepEqual(smooth(null), [])
})

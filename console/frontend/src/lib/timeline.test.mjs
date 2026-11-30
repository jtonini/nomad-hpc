// node --test src/lib/timeline.test.mjs
// A node's timeline (fix 101): the window, the shared rows and the marks.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ms, localIso, windowOf, query, rows, ticksFor, shownGroups, marks, counts, tick, when, value, said, startsLate } from './timeline.js'

const NOW = new Date(2026, 10, 11, 12, 0, 30).getTime()

test('the window: from and to, else a range up to now', () => {
  const p = (s) => new URLSearchParams(s)
  const w = windowOf(p(''), NOW)
  assert.equal(w.range, '24h')
  assert.equal(localIso(w.to), '2026-11-11T12:00')
  assert.equal(localIso(w.from), '2026-11-10T12:00')
  assert.equal(windowOf(p('range=7d'), NOW).to - windowOf(p('range=7d'), NOW).from, 168 * 3600000)
  const fixed = windowOf(p('from=2026-11-10T14:00&to=2026-11-10T18:00'), NOW)
  assert.deepEqual([localIso(fixed.from), localIso(fixed.to), fixed.range], ['2026-11-10T14:00', '2026-11-10T18:00', null])
  assert.equal(windowOf(p('from=2026-11-10T18:00&to=2026-11-10T14:00'), NOW).range, '24h')   // backwards: the default
  assert.equal(query('hpc1', 'n012', w), 'site=hpc1&node=n012&hours=24')
  assert.equal(query('hpc1', 'n012', fixed), 'site=hpc1&node=n012&from=2026-11-10T14%3A00&to=2026-11-10T18%3A00')
})

test('every chart takes the same rows', () => {
  const r = rows({ cpu_alloc_pct: [['2026-11-10T12:00', 50], ['2026-11-10T12:05', 75]],
                   temp_c: [['2026-11-10T12:05', 61]] })
  assert.deepEqual(r, [{ t: ms('2026-11-10T12:00'), cpu_alloc_pct: 50, temp_c: null },
                       { t: ms('2026-11-10T12:05'), cpu_alloc_pct: 75, temp_c: 61 }])
  // a gap: a row of nulls breaks every line
  const gap = rows({ cpu_alloc_pct: [['2026-11-10T12:00', 50], ['2026-11-10T13:00', 50]] }, 5 * 60000)
  assert.deepEqual(gap.map((x) => [localIso(x.t), x.cpu_alloc_pct]),
                   [['2026-11-10T12:00', 50], ['2026-11-10T12:05', null], ['2026-11-10T13:00', 50]])
  const g = shownGroups({ series: { cpu_alloc_pct: [], temp_c: [], gpu_temp_c: [] } })
  assert.deepEqual(g.map((x) => [x.id, x.keys]), [['cpu', ['cpu_alloc_pct']], ['temperature', ['temp_c', 'gpu_temp_c']]])
})

test('marks: spans and moments, failed jobs in red, kinds switched off', () => {
  const events = [
    { at: '2026-11-10T22:00:00', until: '2026-11-11T00:00:00', kind: 'state', condition: 'down', text: 'down' },
    { at: '2026-11-11T01:00:00', kind: 'state', condition: 'up', text: 'in service' },
    { at: '2026-11-10T14:00:00', kind: 'job', what: 'started', text: 'job 1 started' },
    { at: '2026-11-10T16:00:00', kind: 'job', what: 'ended', state: 'FAILED', text: 'job 1 ended (failed)' },
    { at: '2026-11-10T15:50:00', kind: 'oom', text: 'out of memory' },
  ]
  const m = marks(events)
  assert.equal(m.spans.length, 1)
  assert.equal(m.spans[0].x2 - m.spans[0].x1, 2 * 3600000)
  assert.deepEqual(m.moments.map((x) => [x.kind, x.colour]), [['job', '#22c55e'], ['job', '#ef4444'], ['oom', '#f97316']])
  assert.equal(marks(events, { job: false }).moments.length, 1)
  assert.deepEqual(counts(events), { state: 2, job: 2, oom: 1 })
})

test('times and values in words', () => {
  const t = ms('2026-11-10T14:05')
  assert.equal(tick(t, 24), '14:05')
  assert.equal(tick(t, 72), 'Tue 14:00')
  assert.equal(tick(t, 720), '11/10')
  assert.equal(when('2026-11-10T14:05:00'), 'Tue 11/10 14:05')
  assert.equal(value(61.4, '°C'), '61 °C')
  assert.equal(value(null, '%'), '—')
  assert.equal(said([['a', 10], ['b', 30]], 'Cores allocated', '%'), 'Cores allocated: from 10% to 30%, 20% on average')
})

test('ticks at round times', () => {
  const day = ticksFor(ms('2026-11-10T12:07'), ms('2026-11-11T12:07'))
  assert.equal(localIso(day[0]), '2026-11-10T14:00')
  assert.equal(day[1] - day[0], 2 * 3600000)
  assert.ok(day.length <= 12)
  const week = ticksFor(ms('2026-11-04T12:00'), ms('2026-11-11T12:00'))
  assert.deepEqual([localIso(week[0]), week.length], ['2026-11-05T00:00', 7])
})

// Fix 123: a line whose readings begin partway through the window.
test('startsLate: the first reading, when it comes well after the window starts', () => {
  const from = ms('2026-11-08T00:00:00')
  const pts = [['2026-11-08T00:00:00', null], ['2026-11-13T16:00:00', 3.1], ['2026-11-13T16:30:00', 3.0]]
  assert.equal(startsLate(pts, from, 1800000), ms('2026-11-13T16:00:00'))
  assert.equal(startsLate([['2026-11-08T00:30:00', 2]], from, 1800000), null)   // within the first hour
  assert.equal(startsLate([], from, 1800000), null)
  assert.equal(startsLate(undefined, from), null)
})

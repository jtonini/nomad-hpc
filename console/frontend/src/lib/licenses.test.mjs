import { test } from 'node:test'
import assert from 'node:assert/strict'
import { badge, daysList, endDay, grouped, groupOf, homeLine, whenRead } from './licenses.js'

const row = (o) => ({ site: 'kimweb', name: 'Workbench', renew: true, state: 'ok', days: 200, problem: null,
  stale: false, never: false, ...o })

test('fix 137: each license in one group, the most pressing first', () => {
  assert.equal(groupOf(row({ state: 'soon', days: 5 })), 'renew')
  assert.equal(groupOf(row({ state: 'ended', days: -3 })), 'renew')
  assert.equal(groupOf(row({ state: 'soon', days: 5, problem: 'x' })), 'renew')
  assert.equal(groupOf(row({ problem: 'sudo asks for a password' })), 'unread')
  assert.equal(groupOf(row({ stale: true })), 'unread')
  assert.equal(groupOf(row({ state: 'no end', days: null, never: true })), 'never')
  assert.equal(groupOf(row({ state: 'not renewing', renew: false, days: -360 })), 'stopped')
  assert.equal(groupOf(row({})), 'later')
  const g = grouped([row({}), row({ name: 'Connect', state: 'not renewing', renew: false }), row({ name: 'S', state: 'soon', days: 3 })])
  assert.deepEqual(g.map((x) => [x.key, x.rows.map((r) => r.name)]),
    [['renew', ['S']], ['later', ['Workbench']], ['stopped', ['Connect']]])
})

test('fix 137: the badge says it in words, its tone too', () => {
  assert.deepEqual(badge(row({ days: 5 })), { big: '5', small: 'days left', tone: 'bad' })
  assert.deepEqual(badge(row({ days: 1 })), { big: '1', small: 'day left', tone: 'bad' })
  assert.deepEqual(badge(row({ days: 20 })), { big: '20', small: 'days left', tone: 'warn' })
  assert.deepEqual(badge(row({ days: 0 })), { big: 'Today', small: 'ends today', tone: 'bad' })
  assert.deepEqual(badge(row({ days: -360 })), { big: 'Ended', small: '360 days ago', tone: 'bad' })
  assert.deepEqual(badge(row({ days: -360, renew: false })), { big: 'Ended', small: '360 days ago', tone: 'calm' })
  assert.equal(badge(row({ days: null, never: true })).big, 'No end')
  assert.equal(badge(row({ days: null })).small, 'not known')
})

test("fix 137: Home's line names the most pressing, and how many more", () => {
  assert.equal(homeLine({ licenses: [row({})] }), null)
  assert.deepEqual(homeLine({ licenses: [row({ state: 'soon', days: 5 }), row({ name: 'Math', problem: 'x' })] }),
    { text: 'Workbench (kimweb) ends in 5 days', more: 1, tone: 'bad' })
  assert.equal(homeLine({ licenses: [row({ state: 'ended', days: -1 })] }).text, 'Workbench (kimweb) ended 1 day ago')
  assert.equal(homeLine({ licenses: [row({ name: 'Math', site: 'patlab', problem: 'x' })] }).text,
    "nomad can't read when Math (patlab) ends")
})

test('fix 137: dates and lists in words', () => {
  const now = new Date(2026, 10, 18)
  assert.equal(whenRead('2026-11-18T14:05:09', now), '18 Nov 14:05')
  assert.equal(whenRead('2025-11-23', now), '23 Nov 2025')
  assert.equal(whenRead('', now), '')
  assert.equal(endDay('2026-11-23T08:00'), 'Mon 23 Nov 2026')
  assert.equal(daysList([60, 30, 14, 7, 1]), '60, 30, 14, 7 and 1')
  assert.equal(daysList([45]), '45')
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { agoWords, caseWords, filtered, fullWords, keyOf, labsWords, nextStates, pct, tb, totalWords } from './coldData.js'

const ROWS = [
  { person: 'ann', server: 'fs1', path: '/home', unchanged_bytes: 3e12, labs: [{ lab: 'pmorgan$', name: 'Morgan Lab', pis: ['pmorgan'], pi: false }],
    case: { ref: 'REQ-0013', said: 'contacted', open: true, opened_at: '2026-10-01T09:00:00', updated_at: '2026-11-02T10:00:00' } },
  { person: 'pmorgan', server: 'fs1', path: '/scratch', unchanged_bytes: 8e12, labs: [{ lab: 'pmorgan$', name: 'Morgan Lab', pis: ['pmorgan'], pi: true }],
    case: { ref: 'REQ-0011', said: 'kept', open: false, reason: 'reference data', opened_at: '2026-09-01T09:00:00' } },
  { person: 'zed', server: 'fs2', path: '/data', unchanged_bytes: 1.5e12, labs: [], case: null },
]

test('sizes, shares and days, in words (fix 109)', () => {
  assert.equal(tb(3.25e12), '3.3 TB')
  assert.equal(tb(12345e12), '12,345.0 TB')
  assert.equal(tb(1e10), '< 0.1 TB')
  assert.equal(tb(null), '–')
  assert.equal(pct(0.904), '90%')
  const now = new Date(2026, 10, 12, 12)
  assert.equal(agoWords('2026-11-12T08:00:00', now), 'today')
  assert.equal(agoWords('2026-11-09', now), '3 days ago')
  assert.equal(agoWords('2026-10-20', now), '3 weeks ago')
  assert.equal(agoWords('2025-09-01', now), '14 months ago')
  assert.equal(agoWords('2022-01-01', now), '4 years ago')
  assert.equal(agoWords(null, now), '')
})

test('labs, cases and paths, in words', () => {
  assert.equal(labsWords(ROWS[0].labs), 'Morgan Lab, PI pmorgan')
  assert.equal(labsWords(ROWS[1].labs), 'Morgan Lab (PI)')
  assert.equal(labsWords([]), 'in no lab group now')
  assert.equal(caseWords(ROWS[0].case), 'REQ-0013 · contacted · 2026-11-02')
  assert.equal(caseWords(ROWS[1].case), 'REQ-0011 · kept · 2026-09-01: reference data')
  assert.equal(caseWords(null), '')
  assert.deepEqual(nextStates(['to_contact', 'contacted', 'moving', 'keep', 'moved'], 'contacted'),
    ['to_contact', 'moving', 'keep', 'moved'])
  assert.equal(fullWords({ server: 'fs1', path: '/home', full_share: 0.9, listed_bytes: 3e12 }),
    "fs1:/home is 90% full; 3.0 TB of it hasn't changed in a year.")
  assert.equal(keyOf(ROWS[0]), 'ann|fs1|/home')
})

test('which rows a filter keeps', () => {
  const people = (rows) => rows.map((r) => r.person)
  assert.deepEqual(people(filtered(ROWS)), ['ann', 'pmorgan', 'zed'])
  assert.deepEqual(people(filtered(ROWS, { show: 'none' })), ['zed'])
  assert.deepEqual(people(filtered(ROWS, { show: 'open' })), ['ann'])
  assert.deepEqual(people(filtered(ROWS, { show: 'closed' })), ['pmorgan'])
  assert.deepEqual(people(filtered(ROWS, { server: 'fs2' })), ['zed'])
  assert.deepEqual(people(filtered(ROWS, { text: 'morgan' })), ['ann', 'pmorgan'])
  assert.deepEqual(people(filtered(ROWS, { text: 'req-0013' })), ['ann'])
  assert.deepEqual(people(filtered(ROWS, { text: 'fs2:/da' })), ['zed'])
  assert.equal(totalWords(filtered(ROWS, { server: 'fs1' })), '2 people, 11.0 TB')
  assert.equal(totalWords([]), '0 people, 0.0 TB')
})

test('fix 138: the rows of those to write to again', () => {
  const rows = [{ person: 'kim', server: 'fs1', path: '/a', labs: [] }, { person: 'pat', server: 'fs1', path: '/b', labs: [] }]
  assert.deepEqual(filtered(rows, { show: 'again', again: { pat: { at: '2026-10-01' } } }).map((r) => r.person), ['pat'])
  assert.deepEqual(filtered(rows, { show: 'again' }), [])
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { coveredOn, firstPicks, hintsOf, needsLook, picked, statusOf, stillToMake, summaryOf, toBase64 } from './labAccounts.js'

const ROWS = [
  { text: 'jdoe', status: 'found', netid: 'jdoe', name: 'Jane Doe', has: [], asked: [] },
  { text: 'Alex Smith', status: 'choose', choices: [{ netid: 'asmith', name: 'Alex Smith', has: [], asked: [] },
    { netid: 'asmith2', name: 'Alexandra Smith', has: ['hpc1'], asked: [] }] },
  { text: 'bkim', status: 'found', netid: 'bkim', name: 'Bo Kim', has: ['hpc1'], asked: ['hpc0'] },
  { text: 'nobody', status: 'not_found' },
  { text: 'jdoe@example.edu', status: 'found', netid: 'jdoe', name: 'Jane Doe', has: [], asked: [] },
]

test('what each line is, in words (fix 102)', () => {
  assert.equal(statusOf(ROWS[0]), '')
  assert.match(statusOf(ROWS[1]), /^2 people of that name/)
  assert.equal(statusOf(ROWS[3]), 'Not found in the campus directory')
  assert.equal(statusOf({ status: 'not_found', why: 'no NetID like that' }), 'Not found: no NetID like that')
  assert.match(statusOf({ status: 'need_first' }), /surname alone/)
  assert.match(statusOf({ status: 'odd' }), /^Not understood/)
  assert.equal(statusOf({ status: 'not_understood', why: 'an address outside example.edu: give their NetID' }),
    'An address outside example.edu: give their NetID')
  assert.deepEqual(hintsOf(ROWS[2]), ['has an account on hpc1', 'already asked for on hpc0'])
  assert.deepEqual(coveredOn(ROWS[2], ['hpc1', 'hpc0', 'hpc3']), ['hpc1', 'hpc0'])
})

test('who is picked, and who is sent', () => {
  const picks = firstPicks(ROWS, ['hpc1', 'hpc0'])
  assert.deepEqual(picks, { 0: 'jdoe', 1: null, 2: null, 3: null, 4: 'jdoe' })   // bkim: covered on both
  assert.equal(firstPicks(ROWS, ['hpc1', 'hpc3'])[2], 'bkim')                // still needs hpc3
  assert.equal(needsLook(ROWS, picks), 2)                                       // Alex Smith, nobody
  picks[1] = 'asmith2'
  assert.equal(needsLook(ROWS, picks), 1)
  assert.deepEqual(picked(ROWS, picks), [{ netid: 'jdoe', name: 'Jane Doe' }, { netid: 'asmith2', name: 'Alexandra Smith' }])
})

test('a request in a line, and a file as base64', () => {
  const req = { people: [{ netid: 'a', site: 'hpc1', state: 'made' }, { netid: 'a', site: 'hpc0', state: 'asked' },
    { netid: 'b', site: 'hpc1', state: 'made' }] }
  assert.equal(summaryOf(req), '2 people on hpc0, hpc1 · 3 accounts: 2 made, 1 asked for')
  assert.equal(summaryOf({ people: [{ netid: 'a', site: 'hpc1', state: 'asked' }] }), '1 person on hpc1 · 1 asked for')
  assert.equal(stillToMake(1), '1 account still to make')
  const big = new Uint8Array(100_000).map((_, i) => i % 251)
  assert.equal(toBase64(big), Buffer.from(big).toString('base64'))
  assert.equal(toBase64(new TextEncoder().encode('NetID\njdoe\n')), Buffer.from('NetID\njdoe\n').toString('base64'))
})

test('request numbers and the report, in words (fix 108)', async () => {
  const { refOf, periods, dayOf, periodProblem, reportQuery, figuresWords, speedWords, openNowWords } =
    await import('./labAccounts.js')
  assert.equal(refOf({ id: 12, ref: 'REQ-0012' }), 'REQ-0012')
  assert.equal(refOf({ id: 12 }), '#12')                                  // an older nomad
  assert.equal(refOf(null), '')
  const p = periods(new Date(2026, 10, 12))
  assert.deepEqual(p.map((x) => [x.since, x.until]), [['2025-11-12', '2026-11-12'], ['2026-07-01', '2026-11-12'],
    ['2025-07-01', '2026-06-30']])
  assert.equal(p[1].label, 'Since July 2026')
  assert.equal(periods(new Date(2027, 2, 3))[1].since, '2026-07-01')       // March: the year began last July
  assert.equal(dayOf('2026-02-30'), null)
  assert.equal(dayOf('2026-02-28'), '2026-02-28')
  assert.equal(periodProblem('2026-12-01', '2026-11-01'), 'The period starts after it ends.')
  assert.equal(periodProblem('', '2026-11-01'), 'Give both days.')
  assert.equal(periodProblem('2026-01-01', '2026-11-01'), null)
  assert.equal(reportQuery({ since: '2026-07-01', until: '2026-11-12', site: '' }), '?since=2026-07-01&until=2026-11-12')
  assert.equal(reportQuery({ site: 'hpc1' }), '?site=hpc1')
  assert.equal(reportQuery(), '')
  assert.equal(figuresWords({ accounts: 7, people: 4, made: 3, not_made: 1, withdrawn: 1, open: 2 }),
    '7 accounts for 4 people: 3 made, 1 not made, 1 withdrawn, 2 still to make')
  assert.equal(figuresWords({ accounts: 1, people: 1, made: 0, not_made: 0, withdrawn: 0, open: 1 }),
    '1 account for 1 person: 1 still to make')
  assert.equal(speedWords(null), 'none made yet')
  assert.equal(speedWords({ made: 1, median: 1, p90: 1, longest: 1 }), 'made in 1 day')
  assert.equal(speedWords({ made: 3, median: 1.5, p90: 4, longest: 9 }),
    'a median of 1.5 days; 9 in 10 within 4 days; the longest 9 days')
  assert.equal(openNowWords({ accounts: 0 }), 'Nothing still to make.')
  const { monthWords } = await import('./labAccounts.js')
  assert.equal(monthWords('2026-04'), 'Apr 2026')
  assert.equal(monthWords('soon'), 'soon')
  assert.equal(openNowWords({ accounts: 2, requests: 1, oldest: { ref: 'REQ-0011', days: 6 } }),
    '2 accounts still to make now, in 1 request; the oldest, REQ-0011, asked 6 days ago.')
})

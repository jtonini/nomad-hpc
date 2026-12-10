import { test } from 'node:test'
import assert from 'node:assert/strict'
import { batchWords, canRun, filled, resultWords, stopsBatch, toneOf } from './staffRuns.js'

const RUNS = { on: true, sites: { hpc1: { ready: true, kinds: ['make', 'remove'] }, hpc2: { ready: false, kinds: ['make'] } } }

test('a button only where a command is, and the Shell on (1.77.0)', () => {
  assert.equal(canRun(RUNS, 'hpc1', 'make'), true)
  assert.equal(canRun(RUNS, 'hpc1', 'add'), false)
  assert.equal(canRun(RUNS, 'hpc2', 'make'), false)
  assert.equal(canRun(RUNS, 'hpc9', 'make'), false)
  assert.equal(canRun({ ...RUNS, on: false }, 'hpc1', 'make'), false)
  assert.equal(canRun(null, 'hpc1', 'make'), false)
})

test('the command as staff read it before it runs', () => {
  assert.equal(filled('python3 addusers.py -f {pi} -i {netid}', { netid: 'jdoe' }),
    "python3 addusers.py -f (the lab's PI) -i jdoe")
  assert.equal(filled('gpasswd -d {netid} {group}', { netid: 'jdoe', group: 'pmorgan$' }), 'gpasswd -d jdoe pmorgan$')
  assert.equal(filled('x {site}', {}), 'x {site}')
})

test('what a run says', () => {
  const made = { step: 'do', rc: 0, said: 'done, and the check shows it', closed: { state: 'made', email: 'sent' } }
  assert.equal(toneOf(made), 'ok')
  assert.equal(resultWords(made, 'pmorgan'), 'Done, and the check shows it. Marked made; pmorgan was emailed.')
  assert.equal(resultWords({ ...made, closed: { state: 'made', email: 'sent', email_person: 'sent' } }, 'pmorgan'),
    'Done, and the check shows it. Marked made; pmorgan was emailed, and the person who asked too.')
  assert.equal(resultWords({ ...made, closed: { state: 'done' } }), 'Done, and the check shows it. Marked done.')
  const bad = { step: 'do', rc: 2, said: 'it ended with an error (exit 2): nothing closed', closed: null }
  assert.equal(toneOf(bad), 'bad')
  assert.equal(resultWords(bad), 'It ended with an error (exit 2): nothing closed.')
  assert.equal(toneOf({ step: 'preview', rc: 0 }), 'done')
  assert.equal(toneOf({ step: 'do', rc: 0, closed: null }), 'warn')
  assert.equal(toneOf({ step: 'do', rc: null, closed: null }), 'bad')
})

test('a batch: the password stops it, an item\'s own trouble does not; said in a line', () => {
  for (const s of [400, 403, 429, 503]) assert.equal(stopsBatch(s), true)
  for (const s of [404, 409]) assert.equal(stopsBatch(s), false)
  const ok = { step: 'do', rc: 0, closed: { state: 'made' } }
  const err = { step: 'do', rc: 2, closed: null }
  const open = { step: 'do', rc: 0, closed: null }
  assert.equal(batchWords([ok, ok, err, { failed: 'Already made.' }, open]),
    '2 done; 1 ran but not closed; 2 with an error.')
  assert.equal(batchWords([{ step: 'preview', rc: 0 }, { step: 'preview', rc: 0 }]), '2 previewed.')
  assert.equal(batchWords([]), '')
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { allRun, reasonsOf, runsWords, shortName } from './tries.js'

const g = {
  label: 'Q-Chem 7.0', install: '/usr/local/chem.sw/qchem70', runs: ['kevin'],
  not: [
    { machine: 'erica.example.edu', result: 'license', reason: 'the license expired on 12 Sep 2026', since: '2026-11-20T10:00:00' },
    { machine: 'adam', result: 'license', reason: 'the license expired on 12 Sep 2026', since: '2026-11-20T08:00:00' },
    { machine: 'khanh', result: 'nostart', reason: "its setup says it is in /usr/local/qchem70, which isn't on this machine", since: null },
  ],
}

test('runs on N of M', () => {
  assert.equal(runsWords(g), 'runs on 1 of 4')
  assert.equal(runsWords({ runs: [], not: [] }), 'not tried yet')
})

test('the machines it does not run on, by why, the most first', () => {
  const r = reasonsOf(g)
  assert.equal(r.length, 2)
  assert.deepEqual(r[0], { verb: "doesn't run on", reason: 'the license expired on 12 Sep 2026',
                           machines: ['adam', 'erica'], since: '2026-11-20T08:00:00' })
  assert.equal(r[1].verb, "doesn't start on")
  assert.deepEqual(r[1].machines, ['khanh'])
})

test('short names and all-run', () => {
  assert.equal(shortName('kevin.example.edu'), 'kevin')
  assert.equal(allRun([{ runs: ['a'], not: [] }]), true)
  assert.equal(allRun([g]), false)
})

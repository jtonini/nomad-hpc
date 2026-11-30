import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fromWords, savedWords, sortPis, summaryWords } from './piNames.js'

const PIS = [
  { netid: 'tchen', name: 'Taylor Chen', from: 'names', greeting: 'Dear Dr. Chen,' },
  { netid: 'rames', name: null, from: 'none', greeting: 'Dear colleague,' },
  { netid: 'lnovak', name: 'Lee Novak', from: 'account', greeting: 'Dear Dr. Novak,' },
]

test('those without a name first, then by NetID (fix 147)', () => {
  assert.deepEqual(sortPis(PIS).map((p) => p.netid), ['rames', 'lnovak', 'tchen'])
  assert.deepEqual(sortPis(undefined), [])
})

test('how many have a name, and how the rest are greeted', () => {
  assert.equal(summaryWords(PIS), '2 of 3 PIs have a name; the emails greet the other one "Dear colleague,".')
  assert.equal(summaryWords(PIS.slice(1, 2).concat({ netid: 'kfisher', name: null })),
    '0 of 2 PIs have a name; the emails greet the other 2 "Dear colleague,".')
  assert.equal(summaryWords([PIS[0], PIS[2]]), 'Both PIs have a name.')
  assert.equal(summaryWords([PIS[0], PIS[2], { netid: 'gward', name: 'Gale Ward' }]), 'All 3 PIs have a name.')
  assert.equal(summaryWords([]), null)
})

test('a name from the account says so; one written here says nothing more', () => {
  assert.equal(fromWords(PIS[2]), 'from their account')
  assert.equal(fromWords(PIS[0]), null)
  assert.equal(fromWords(PIS[1]), null)
})

test('what a change did', () => {
  assert.equal(savedWords('rames', { changes: ['rames = Robin Ames'], greeting: 'Dear Dr. Ames,', backup: '/x/nomad.toml.bak-names-1' }),
    'rames: the emails now say "Dear Dr. Ames,". A copy of nomad.toml from before: /x/nomad.toml.bak-names-1')
  assert.equal(savedWords('rames', { changes: [], greeting: 'Dear Dr. Ames,' }),
    'rames: nothing to change, nomad.toml already says so.')
})

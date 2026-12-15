import { test } from 'node:test'
import assert from 'node:assert/strict'
import { signLabel, signOf } from './signs.js'

test('a sign says a few words, only when there is something to say', () => {
  assert.deepEqual(signOf('jobs', { jobs: { running: 2, waiting: 1 } }), { text: '2 running', you: false })
  assert.deepEqual(signOf('jobs', { jobs: { running: 0, waiting: 3 } }), { text: '3 waiting', you: false })
  assert.equal(signOf('jobs', { jobs: { running: 0, waiting: 0 } }), null)
  assert.equal(signOf('jobs', {}), null)
  assert.equal(signOf('jobs', null), null)
  assert.equal(signOf(undefined, { jobs: { running: 1 } }), null)
})

test('what waits for the person is marked so', () => {
  assert.deepEqual(signOf('approve', { approve: { waiting: 1 } }), { text: '1 to approve', you: true })
  assert.deepEqual(signOf('help', { help: { answered: 1 } }), { text: '1 answer', you: true })
  assert.deepEqual(signOf('help', { help: { answered: 2 } }), { text: '2 answers', you: true })
  assert.deepEqual(signOf('help', { help: { waiting: 3 } }), { text: '3 waiting', you: true })
  assert.deepEqual(signOf('storage', { storage: { late: 1, problems: 0 } }), { text: 'backup late', you: true })
  assert.deepEqual(signOf('storage', { storage: { late: 0, problems: 2 } }), { text: 'backup problem', you: true })
  assert.deepEqual(signOf('accounts', { accounts: { open: 1 } }), { text: '1 asked', you: false })
})

test("staff's signs", () => {
  assert.deepEqual(signOf('alerts', { alerts: { critical: 3 } }), { text: '3 critical', you: true })
  assert.deepEqual(signOf('watch', { watch: { now: 4 } }), { text: '4 now', you: true })
  assert.deepEqual(signOf('licenses', { licenses: { soon: 1 } }), { text: '1 ending', you: true })
})

test('an unknown key, or a count that is not a number, gives no sign', () => {
  assert.equal(signOf('mystery', { mystery: { n: 1 } }), null)
  assert.equal(signOf('alerts', { alerts: { critical: '3' } }), null)
  assert.equal(signOf('alerts', { alerts: 'lots' }), null)
})

test('what a screen reader hears', () => {
  assert.equal(signLabel({ text: '1 to approve', you: true }), ', 1 to approve')
  assert.equal(signLabel(null), '')
})

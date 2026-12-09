import { test } from 'node:test'
import assert from 'node:assert/strict'
import { noAccount, have, missing, unseen, accountWords, askFor, list } from './accounts.js'
import { liveNotes, mergeLive } from './liveJobs.js'

const data = {
  sites: [{ name: 'hpc1', account: 'yes', how: 'asked' }, { name: 'hpc0', account: 'no', how: 'asked' },
          { name: 'interactive1', account: 'unknown', how: null }, { name: 'hpc2', account: 'yes', how: 'seen' }],
  ask: { how: 'pi', labs: ['Lee lab'] },
}

test('fix 133: the gate refusing "no account NAME here" is no account, not a cluster down', () => {
  assert.ok(noAccount('no account amy here'))
  assert.ok(!noAccount("couldn't reach nomad@hpc0: Connection timed out"))
  assert.ok(!noAccount(''))
  assert.ok(!noAccount(null))
})

test('fix 133: which clusters, in plain words', () => {
  assert.deepEqual(have(data), ['hpc1', 'hpc2'])
  assert.deepEqual(missing(data), ['hpc0'])
  assert.deepEqual(unseen(data), ['interactive1'])
  assert.equal(accountWords(data.sites[0]), 'you have an account')
  assert.equal(accountWords(data.sites[1]), 'no account for you yet')
  assert.equal(accountWords(data.sites[2]), "nomad hasn't seen you there yet")
  assert.equal(list(['a', 'b', 'c']), 'a, b and c')
  assert.deepEqual(have(null), [])
})

test('fix 133: how to get an account', () => {
  assert.match(askFor(data.ask).text, /^Ask the PI of Lee lab to ask for one for you/)
  assert.equal(askFor(data.ask).to, undefined)
  assert.match(askFor({ how: 'pi', labs: [] }).text, /^Ask your lab's PI/)
  const pi = askFor({ how: 'request', labs: ['Lee lab'] })
  assert.equal(pi.to, '/lab?tab=members')
  assert.match(pi.text, /Ask for accounts/)
  const anyone = askFor({ how: 'contact', email: 'help@example.edu' })
  assert.equal(anyone.to, '/help?about=account')
  assert.equal(anyone.text, 'Ask Research Computing for one (help@example.edu).')
  assert.equal(askFor({ how: 'contact' }, 'Helpdesk').text, 'Ask Helpdesk for one.')
  assert.equal(askFor({ how: 'contact' }).text, 'Ask Research Computing for one.')
  assert.equal(askFor(null), null)
})

test("fix 133: Home's live notes don't call a cluster with no account for you one that didn't answer", () => {
  const live = { available: true, sites: { hpc1: { ok: true, jobs: [] },
                                           hpc0: { ok: false, error: 'no account amy here' },
                                           hpc3: { ok: false, error: 'Connection timed out' } } }
  const notes = liveNotes(mergeLive([], live))
  assert.ok(notes.some((l) => l.startsWith('hpc3 didn')))
  assert.ok(!notes.some((l) => l.includes('hpc0')))
})

test('where people ask for their own account (1.76.0): ask here, the PI approves', () => {
  const a = askFor({ how: 'self' })
  assert.equal(a.to, '/accounts')
  assert.equal(a.label, 'Ask for an account')
  assert.match(a.text, /your PI approves it/)
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bySite, lastJobOf, quietOnes, saidOf, unanswered, whenOf } from './labCheck.js'

test('the check, in words (fix 89)', () => {
  assert.equal(saidOf(null), 'not answered yet')
  assert.equal(saidOf('here'), 'still in the lab')
  assert.equal(saidOf('left', 'ask'), 'has left; ask the PI first about their data')
  assert.equal(saidOf('guest'), 'a guest')
  assert.equal(unanswered([{ answer: 'here' }, { answer: null }, { answer: 'left', data: null },
    { answer: 'left', data: 'keep' }]), 2)
  assert.equal(whenOf('2026-09-20T10:01:02'), '2026-09-20')
  const sites = bySite([{ site: 'hpc1', n: 1 }, { site: '', n: 2 }, { site: 'hpc0', n: 3 }, { site: 'hpc1', n: 4 }])
  assert.deepEqual(sites.map(([k, v]) => [k, v.map((i) => i.n)]), [['hpc0', [3]], ['hpc1', [1, 4]], ['', [2]]])
})

test('last jobs and the quiet ones (fix 90)', () => {
  assert.equal(lastJobOf({ last_job: '2026-10-02' }), 'last job 2026-10-02')
  assert.equal(lastJobOf({ last_job: null }), 'no job on record')
  assert.equal(lastJobOf({}), '')                           // an older nomad: nothing said
  const qs = [{ netid: 'a', kind: 'member', quiet: true }, { netid: 'b', kind: 'member', quiet: true, answer: 'here' },
    { netid: 'c', kind: 'member', quiet: false }, { netid: 'd', kind: 'claim', quiet: true },
    { netid: 'e', kind: 'member', quiet: true }]
  assert.deepEqual(quietOnes(qs, new Set(['e'])).map((q) => q.netid), ['a'])
})

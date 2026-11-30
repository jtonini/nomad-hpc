import { test } from 'node:test'
import assert from 'node:assert/strict'
import { freeName } from './names.js'

test('a name not taken stays as it is (fix 81)', () => {
  assert.equal(freeName('water.sh', new Set(['water.gjf', 'water.log'])), 'water.sh')
  assert.equal(freeName('water.sh', null), 'water.sh')
  assert.equal(freeName('', new Set(['x'])), '')
})

test('a taken name gets the first free number before its ending (fix 81)', () => {
  assert.equal(freeName('water.sh', new Set(['water.sh'])), 'water-2.sh')
  assert.equal(freeName('water.sh', new Set(['water.sh', 'water-2.sh', 'water-3.sh'])), 'water-4.sh')
  assert.equal(freeName('run.sh', new Set(['run.sh'])), 'run-2.sh')
  assert.equal(freeName('job', new Set(['job'])), 'job-2')
  assert.equal(freeName('.hidden', new Set(['.hidden'])), '.hidden-2')
  assert.equal(freeName('a.tar.gz', new Set(['a.tar.gz'])), 'a.tar-2.gz')
})

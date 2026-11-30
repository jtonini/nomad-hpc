import { test } from 'node:test'
import assert from 'node:assert/strict'
import { askedWords } from './asked.js'

test('fix 128: what the job asked for, beside the advice', () => {
  assert.equal(askedWords({ directive: 'gres', current_value: 4, unit: 'GPUs' }), '4 GPUs')
  assert.equal(askedWords({ directive: 'gres', current_value: 1, unit: 'GPUs' }), '1 GPU')
  assert.equal(askedWords({ directive: 'mem', current_value: 131072, unit: 'MB' }), '128G')
  assert.equal(askedWords({ directive: 'mem', current_value: 1536, unit: 'MB' }), '1.5G')
  assert.equal(askedWords({ directive: 'mem', current_value: 500, unit: 'MB' }), '500M')
  assert.equal(askedWords({ directive: 'time', current_value: 7 * 86400, unit: 'seconds' }), '7-00:00:00')
  assert.equal(askedWords({ directive: 'time', current_value: 5400, unit: 'seconds' }), '01:30:00')
  assert.equal(askedWords({ directive: 'ntasks', current_value: 8, unit: 'cores' }), '8 tasks')
  assert.equal(askedWords({ directive: 'cpus-per-task', current_value: 16, unit: 'cores' }), '16 cores')
  assert.equal(askedWords({ directive: 'cores', current_value: 1, unit: 'cores' }), '1 core')
  for (const nothing of [null, 'text advice', {}, { current_value: 0 }, { current_value: 'x' }]) {
    assert.equal(askedWords(nothing), '')
  }
})

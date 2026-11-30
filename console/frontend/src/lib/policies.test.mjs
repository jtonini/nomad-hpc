import { test } from 'node:test'
import assert from 'node:assert/strict'
import { dayWords, kindWords, updatedWords, viewerOf } from './policies.js'

test('a policy card says when it was updated and what it is', () => {
  assert.equal(dayWords('2026-09-01'), '1 September 2026')
  assert.equal(dayWords('2026-13-01'), '')
  assert.equal(dayWords('soon'), '')
  assert.equal(updatedWords({ kind: 'pdf', updated: '2026-11-15' }), 'Updated 15 November 2026')
  assert.equal(updatedWords({ kind: 'link' }), 'On another site')
  assert.equal(updatedWords({ kind: 'pdf' }), '')
  assert.equal(kindWords('pdf'), 'PDF')
  assert.equal(kindWords('markdown'), 'Text')
  assert.equal(kindWords('nope'), '')
  assert.equal(viewerOf('html'), 'html')
  assert.equal(viewerOf('markdown'), 'text')
  assert.equal(viewerOf('link'), null)
})

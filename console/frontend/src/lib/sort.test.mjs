import { test } from 'node:test'
import assert from 'node:assert/strict'
import { nextSort, sortRows } from './sort.js'

test('rows sort by a column, blanks last both ways, ties kept (fix 66)', () => {
  const rows = [{ n: 'b', v: 2 }, { n: 'A', v: null }, { n: 'c', v: 9 }, { n: 'a2', v: 2 }]
  assert.deepEqual(sortRows(rows, 'v', 'desc').map((r) => r.n), ['c', 'b', 'a2', 'A'])
  assert.deepEqual(sortRows(rows, 'v', 'asc').map((r) => r.n), ['b', 'a2', 'c', 'A'])
  assert.deepEqual(sortRows(rows, 'n', 'asc').map((r) => r.n), ['A', 'a2', 'b', 'c'])
  // an accessor's blank is a blank (null stays last), not -0
  const neg = { x: (r) => (r.v == null ? null : -r.v) }
  assert.deepEqual(sortRows(rows, 'x', 'asc', neg).map((r) => r.n), ['c', 'b', 'a2', 'A'])
  assert.deepEqual(sortRows(rows, 'x', 'desc', neg).map((r) => r.n), ['b', 'a2', 'c', 'A'])
  assert.deepEqual(sortRows(undefined, 'v', 'asc'), [])
})

test('a click flips the column, another starts its own way', () => {
  assert.deepEqual(nextSort({ key: 'jobs', dir: 'desc' }, 'jobs'), { key: 'jobs', dir: 'asc' })
  assert.deepEqual(nextSort({ key: 'jobs', dir: 'desc' }, 'name', 'asc'), { key: 'name', dir: 'asc' })
})

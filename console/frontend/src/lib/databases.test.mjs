// fix 143: the databases card's sizes and "full in"
import test from 'node:test'
import assert from 'node:assert/strict'
import { fmtBytes, fullIn } from './databases.js'

test('sizes as nomad db status says them', () => {
  assert.equal(fmtBytes(14_330_000_000), '14.33 GB')
  assert.equal(fmtBytes(77_200_000), '77.2 MB')
  assert.equal(fmtBytes(50_000), '50 kB')
  assert.equal(fmtBytes(-3_540_000_000), '−3.54 GB')
  assert.equal(fmtBytes(null), '—')
})

test('TB past 1,000 GB (fix 144)', () => {
  assert.equal(fmtBytes(112_548_260_000_000), '112.55 TB')
  assert.equal(fmtBytes(999_000_000_000), '999.00 GB')
  assert.equal(fmtBytes(7_377_710_000_000), '7.38 TB')
})

test('full in days, years past two', () => {
  assert.equal(fullIn(45), '45 days')
  assert.equal(fullIn(4800), '13 years')
  assert.equal(fullIn(null), '—')
})

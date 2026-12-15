import { test } from 'node:test'
import assert from 'node:assert/strict'
import { backupRow, barWords, oldWords, otherRulerShort, recentWords, plainDay, shortDay, shortWhen, sortLines, whenWords } from './myStorage.js'

const NOW = new Date(2026, 11, 15, 12, 30)

test('days and times, short', () => {
  assert.equal(shortDay('2026-12-15T05:14:09', NOW), 'today')
  assert.equal(shortDay('2026-12-14T23:41:00', NOW), 'yesterday')
  assert.match(shortDay('2026-12-04T10:00:00', NOW), /Dec/)
  assert.doesNotMatch(shortDay('2026-12-04T10:00:00', NOW), /2026/)
  assert.match(shortDay('2025-10-22T10:00:00', NOW), /2025/)
  assert.equal(shortDay(null, NOW), '—')
  assert.match(shortWhen('2026-12-14T23:41:00', NOW), /^yesterday 11:41/)
  assert.match(shortWhen('2026-12-01T09:05:00', NOW), /, 9:05/)
  assert.doesNotMatch(plainDay('2026-12-15T05:00:00', NOW), /today/)
})

test('a backup in one row', () => {
  const r = backupRow({ system: 'nas1', covers: ['/scratch/lab1', '/scratch/lab1_shared'], in_folders: true,
                        finished_at: '2026-12-14T23:41:00', summary: true, uploaded: 0, ok: true, format: 'nomad' }, false, NOW)
  assert.equal(r.system, 'nas1')
  assert.equal(r.what, 'your folders in /scratch/lab1 and /scratch/lab1_shared')
  assert.match(r.last, /^yesterday/)
  assert.equal(r.did, 'nothing new to copy')
  assert.equal(r.lead, 'your folders in')
  assert.deepEqual(r.covers, ['/scratch/lab1', '/scratch/lab1_shared'])
})

test("the bar's legend, in plain words", () => {
  assert.equal(recentWords(365), 'changed in the last year')
  assert.equal(oldWords(365), 'not changed in a year')
  assert.equal(recentWords(180), 'changed in the last 180 days')
})

const L = (server, path, more = {}) => ({
  server, path, used_bytes: 1e12, change_bytes: 0, as_of: '2026-12-15T11:17:00', compared_with: '2026-11-15T11:17:00',
  scan: { bytes: 1e12, older2_bytes: 5e11, scanned_at: '2026-12-15T02:00:00', scanned_to: '2026-12-15T02:00:00', ages: [180, 365] },
  ...more })

test('the times are said once, and on a line only where they differ', () => {
  const s = sortLines([
    L('fs1', '/home'),
    L('fs1', '/scratch', { as_of: '2026-12-14T09:00:00' }),
    L('nas', '/pool/a', { compared_with: null }),
  ], 30, NOW)
  assert.deepEqual(s.lines.map((p) => p.note), ['', 'read yesterday 9:00 AM', 'no reading 30 days back yet'])
  assert.deepEqual(s.lines.map((p) => p.first), [true, false, true])
  assert.match(whenWords(s, 30, NOW), /^Read today 11:17 AM; the 30-day change is since Nov 15\. Folders scanned Dec 15\.$/)
})

test('empty lines are named apart, copies kept apart, quotas only when some', () => {
  const s = sortLines([
    L('fs1', '/home', { used_bytes: 2e12 }),
    L('hpc', '/scratch', { used_bytes: null, by_scan: true, scan: { bytes: 0, older2_bytes: 0 } }),
    L('nas', '/pool/a', { copy_of: 'fs1', copy_of_path: '/scratch/a' }),
  ], 30, NOW)
  assert.deepEqual(s.lines.map((p) => p.path), ['/home'])
  assert.deepEqual(s.empty.map((p) => p.path), ['/scratch'])
  assert.deepEqual(s.copies.map((p) => p.note), ['copy of fs1:/scratch/a'])
  assert.equal(s.copies[0].share, 0.5)
  assert.equal(s.quotas, false)
  assert.equal(sortLines([L('fs1', '/home', { hard_bytes: 5e12 })]).quotas, true)
})

test("a line's bar: its share of the largest and how much is old", () => {
  const s = sortLines([L('a', '/x', { used_bytes: 4e12, scan: { bytes: 4e12, older2_bytes: 3e12 } }),
                       L('a', '/y', { used_bytes: 1e12, scan: null }),
                       L('b', '/z', { used_bytes: 2e12, scan: { bytes: 1e12, older2_bytes: 2e12 } })], 30, NOW)
  assert.deepEqual(s.lines.map((p) => p.share), [1, 0.25, 0.5])
  assert.deepEqual(s.lines.map((p) => p.old), [0.75, null, 1])
  assert.equal(barWords(s.lines[0], false), "4.0 TB; 75% of what's in your folders there unchanged in a year")
  assert.match(barWords(s.lines[1], false), /no folder scan yet/)
})

test('a folder scan much older than the rest is said on its line', () => {
  const s = sortLines([L('fs1', '/home'), L('fs1', '/scratch', { scan: { bytes: 1, older2_bytes: 0, scanned_at: '2026-11-20T02:00:00' } })], 30, NOW)
  assert.match(s.lines[1].note, /^folders last scanned Nov 20$/)
  assert.match(whenWords(s, 30, NOW), /Folders scanned Nov 20 to Dec 15\.$/)
})

test('the other ruler, in a few words', () => {
  assert.equal(otherRulerShort(33.5e12, false), '30.5 TiB as du -h counts')
  assert.equal(otherRulerShort(33.5e12, true), '33.5 TB as disks are sold')
  assert.equal(otherRulerShort(500, false), null)
})

test('a day alone is that day here, wherever here is', () => {
  const now = new Date(2026, 11, 15, 14, 0)
  assert.equal(plainDay('2027-01-05', now), new Date(2027, 0, 5).toLocaleDateString(undefined,
    { month: 'short', day: 'numeric', year: 'numeric' }))
  assert.equal(shortDay('2026-12-14', now), 'yesterday')
})

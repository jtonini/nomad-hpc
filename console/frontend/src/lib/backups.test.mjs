import { test } from 'node:test'
import assert from 'node:assert/strict'
import { backupSentence, cellParts, cellWords, coversWords, didWords, nightLabel, nightTone, nightWords, personLine } from './backups.js'

const B = { system: 'S3', covers: ['~/backedup', '~/shared'], finished_at: '2026-12-14T00:01:30', summary: true,
            uploaded: 3, bytes: 120e6, failed: 0, ok: true, late: false }

test('what it copies, in words', () => {
  assert.equal(coversWords(['~/backedup', '~/shared']), '~/backedup and ~/shared')
  assert.equal(coversWords(['~/a', '~/b', '~/c']), '~/a, ~/b and ~/c')
  assert.equal(coversWords(['~/a']), '~/a')
  assert.equal(coversWords([]), 'your folders')
})

test('what the last run did', () => {
  assert.equal(didWords(B), '3 files (120.0 MB) copied')
  assert.equal(didWords({ ...B, uploaded: 0, bytes: 0 }), 'nothing new to copy')
  assert.equal(didWords({ ...B, uploaded: 1, bytes: 2e3, failed: 2 }), '1 file (2 KB) copied, 2 files not copied')
  assert.equal(didWords({ ...B, summary: false }), 'it stopped before saying what it copied')
})

test("a person's own line", () => {
  const ok = personLine(B)
  assert.equal(ok.tone, 'ok')
  assert.match(ok.text, /^S3: ~\/backedup and ~\/shared are copied every night\. Last run .+: 3 files \(120\.0 MB\) copied\.$/)
  const bad = personLine({ ...B, ok: false, failed: 4, uploaded: 0, bytes: 0 })
  assert.equal(bad.tone, 'warn')
  assert.match(bad.text, /nothing new to copy, 4 files not copied\. Research Computing is told\.$/)
  const late = personLine({ ...B, late: true, covers: ['~/backedup'] })
  assert.match(late.text, /^S3: ~\/backedup is copied every night\. The last copy was .+: none since\./)
})

test('a night, for staff', () => {
  const n = { started: 95, results: 81, files: 12, bytes: 3e9, problems: [{ user: 'ann' }], missing: ['bo', 'cy'] }
  assert.equal(nightWords(n), '95 started · 81 with a result · 12 files (3.0 GB) copied · 1 person with a problem · 2 people left no result')
  assert.equal(nightTone(n), 'warn')
  const quiet = { started: null, results: 4, files: 0, bytes: 0, problems: [], missing: [] }
  assert.equal(nightWords(quiet), '4 with a result · nothing new copied')
  assert.equal(nightTone(quiet), 'ok')
})

test("a PI's line and sentence", () => {
  assert.equal(cellWords(null), 'none known')
  assert.match(cellWords({ system: 'S3', covers: ['~/backedup'], at: '2026-12-14T00:01:30', ok: true }), /^S3: ~\/backedup only, /)
  assert.equal(cellWords({ system: 'S3', covers: [], ok: false }), 'S3: copied, a problem')
  assert.equal(cellWords({ system: 'S3', covers: ['~/x'], ok: true, late: true }), 'S3: ~/x only, late')
  assert.equal(backupSentence({ known: 0, systems: [] }), 'NØMAÐ knows of no backup of it.')
  assert.equal(backupSentence(undefined), 'NØMAÐ knows of no backup of it.')
  assert.equal(backupSentence({ known: 2, systems: [{ name: 'S3', covers: ['~/backedup', '~/shared'] }] }),
    'Part of it is backed up (~/backedup and ~/shared to S3); the rest has no backup NØMAÐ knows of.')
})

test('a night as a local date, and the PI cell in two parts', () => {
  const label = nightLabel('2026-12-13')
  assert.match(label, /13/)
  assert.doesNotMatch(label, /12(?!\d)/)
  assert.equal(nightLabel('odd'), 'odd')
  assert.deepEqual(cellParts(null), ['none known', ''])
  const [what, when] = cellParts({ system: 'S3', covers: ['~/backedup', '~/shared'], at: '2026-12-14T00:04:00', ok: true })
  assert.equal(what, 'S3: ~/backedup and ~/shared only')
  assert.match(when, /14/)
})

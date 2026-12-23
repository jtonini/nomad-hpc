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
  assert.equal(cellWords(null), 'no copy known')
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
  assert.deepEqual(cellParts(null), ['no copy known', ''])
  const [what, when] = cellParts({ system: 'S3', covers: ['~/backedup', '~/shared'], at: '2026-12-14T00:04:00', ok: true })
  assert.equal(what, 'S3: ~/backedup and ~/shared only')
  assert.match(when, /14/)
})

test("a lab's NAS copying the lab's folders (1.80.0)", () => {
  const N = { system: 'nas1', covers: ['/scratch/lab1', '/scratch/lab2'], finished_at: '2026-12-15T01:10:00', summary: true,
              uploaded: 2, bytes: 4e6, failed: 0, errors: 0, ok: true, late: false, format: 'nomad', in_folders: true, told: false }
  assert.match(personLine(N).text, /^nas1: your folders in \/scratch\/lab1 and \/scratch\/lab2 are copied every night\. Last run .+: 2 files \(4\.0 MB\) copied\.$/)
  const soft = personLine({ ...N, ok: false, failed: 3 })
  assert.equal(soft.tone, 'warn')
  assert.match(soft.text, /2 files \(4\.0 MB\) copied, 3 files it couldn't read \(someone else's\)\.$/)
  const hard = personLine({ ...N, ok: false, errors: 1, told: true })
  assert.match(hard.text, /1 folder not copied\. Research Computing is told\.$/)
  const unread = personLine({ system: 'S3', covers: ['~/backedup'], finished_at: '2026-12-15T00:30:00', unread: true, ok: false })
  assert.equal(unread.tone, 'muted')
  assert.match(unread.text, /its result can't be read here, so NØMAÐ can't say how it went\.$/)
  assert.deepEqual(cellParts({ system: 'nas1', folders: true, covers: ['/scratch/lab1'], said: 'nas1: /scratch/lab1', ok: true, at: '2026-12-15T01:10:00' })[0],
    'nas1: /scratch/lab1')
  assert.equal(cellParts({ system: 'S3', covers: ['~/b'], unread: true, ok: false })[1], "result can't be read")
  const n = { started: 4, results: 3, files: 2, bytes: 4e6, problems: [], missing: [], unread: 1, notes: ["a folder of the cluster couldn't be listed"] }
  assert.equal(nightWords(n), "4 started · 3 with a result · 2 files (4.0 MB) copied · 1 result NØMAÐ can't read · a folder of the cluster couldn't be listed")
  assert.equal(nightTone(n), 'warn')
  assert.equal(backupSentence({ known: 1, systems: [{ name: 'nas1', covers: ['/scratch/lab1'] }] }),
    'Part of it is backed up (/scratch/lab1 to nas1); the rest has no backup NØMAÐ knows of.')
})

test('a nightly rsync copy of a whole place, and where else the same files are (1.92.0)', () => {
  const n = { format: 'rsync', results: 1, files: 1234, bytes: 23e9, problems: [], notes: [] }
  assert.equal(nightWords(n), '1234 changed files (23.0 GB) copied')
  assert.equal(nightWords({ ...n, files: 0, bytes: 0 }), 'nothing new to copy')
  assert.equal(nightWords({ ...n, problems: [{ user: '*', problem: 'no room left where it copies to' }] }),
    '1234 changed files (23.0 GB) copied · no room left where it copies to')
  assert.equal(nightWords({ format: 'rsync', results: 0, problems: [] }), 'no copy this night')
  assert.equal(nightTone({ ...n, problems: [{ user: '*', problem: 'rsync exited 12' }] }), 'warn')
  const [what, when] = cellParts({ system: 'nas2: home', said: 'nas2: home', nightly: true,
                                   folders: true, covers: ['/mnt/pool/home'], at: '2026-12-23T02:23:00', ok: true })
  assert.equal(what, 'copied nightly to nas2: home')
  assert.match(when, /23/)
  assert.equal(cellWords(null, [{ place: 'nas3:/mnt/pool/home', backup: true }], 1, 1),
    'same files also on nas3:/mnt/pool/home')
  assert.equal(cellWords(null, [{ place: 'b:/x', backup: false }, { place: 'c:/y', backup: false }], 1, 3),
    '1 of 3 folders also on b:/x, c:/y')
  assert.equal(cellWords(null, [], 0, 2), 'no copy known')
})

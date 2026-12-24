import { test } from 'node:test'
import assert from 'node:assert/strict'
import { groupWords, kindWords, moreWords, placeWords, roleWords, summaryWords, seenWords, fingerprintWords } from './storageCopies.js'

const GB = 1e9
const DATA = {
  listed: 2,
  totals: { groups: 3, same: 2, maybe: 1, with_more: 2, extra_bytes: 12 * GB, backups: 1, backup_bytes: 5 * GB },
  groups: [
    { kind: 'files', name: 'ann', bytes: 5 * GB, extra_bytes: 5 * GB, places: [
      { server: 'new', where: '/mnt/new/ann', role: 'kept', why: 'newest', newest: '2026-12-01', bytes: 5 * GB, complete: true },
      { server: 'old', where: '/mnt/old/ann', role: 'also', newest: '2025-01-01', bytes: 5 * GB, complete: true },
      { server: 'bk', where: '/mnt/bk/ann', role: 'backup', why: 'set', backup_of: 'new', newest: '2026-12-01', bytes: 5 * GB }] },
    { kind: 'maybe', name: null, bytes: 7 * GB, extra_bytes: 7 * GB, places: [
      { server: 'old', where: '/mnt/old/x', role: 'kept', why: 'newest', newest: '2026-01-01', bytes: 7 * GB },
      { server: 'new', where: '/mnt/new/y', role: 'also', newest: '2025-01-01', bytes: 6.8 * GB, complete: false }] }],
}

test('the first line says how many, the space beyond one, and the backups apart', () => {
  assert.equal(summaryWords(DATA, 'me'),
    '2 of your folders are in more than one place, taking 12.0 GB beyond one copy of each. ' +
    '1 copy is a backup (5.0 GB), as intended: not counted.')
  assert.match(summaryWords(DATA, 'lab'), /^2 of your lab's folders are/)
  assert.match(summaryWords(DATA, 'all'), /^2 folders are in more than one place, taking 12.0 GB/)
  const one = { totals: { ...DATA.totals, with_more: 1, backups: 0 } }
  assert.equal(summaryWords(one, 'me'), '1 of your folders is in more than one place, taking 12.0 GB beyond one copy of it.')
  const none = { totals: { with_more: 0, extra_bytes: 0, backups: 0, backup_bytes: 0 } }
  assert.equal(summaryWords(none, 'all'), 'No folder is in more than one place, apart from backups.')
  assert.equal(summaryWords(none, 'me'), 'None of your folders is in more than one place, apart from backups.')
  assert.equal(summaryWords(null), '')
  assert.match(summaryWords({ ...DATA, between_people: 2 }, 'all'),
               /2 folders hold the same files as someone else's: not counted, as each person may need their own\.$/)
})

test('a match and its places', () => {
  const [ann, x] = DATA.groups
  assert.equal(groupWords(ann), 'Same files “ann”: 5.0 GB in 3 places, 5.0 GB beyond one')
  assert.equal(groupWords(x), 'Maybe an older copy (different names): 7.0 GB in 2 places, 7.0 GB beyond one')
  assert.equal(groupWords({ ...ann, kind: 'size' }), 'Same size “ann”: 5.0 GB in 3 places, 5.0 GB beyond one')
  assert.match(kindWords(ann), /same name and size/)
  assert.match(kindWords({ kind: 'size' }), /not compared file by file/)
  assert.match(kindWords(x), /older or newer copy/)
  const day = (t) => String(t).slice(0, 10)
  assert.equal(placeWords(ann.places[0], ann, day), 'kept: changed last · last change 2026-12-01')
  assert.equal(placeWords(ann.places[2], ann, day), 'its backup: a backup of new · last change 2026-12-01')
  assert.equal(roleWords({ role: 'kept', why: 'no_backup' }), 'kept: this server has no backup')
  assert.equal(roleWords({ role: 'backup', why: 'no_backup', backup_of: 'hpc1' }), 'its backup: hpc1 has none of its own')
  assert.equal(placeWords(x.places[1], x, day), 'another copy · last change 2025-01-01 · 6.8 GB · its scan not finished')
})

test('more matches than shown', () => {
  assert.equal(moreWords(DATA, 1), '1 more match')
  assert.equal(moreWords({ ...DATA, listed: 2, totals: { ...DATA.totals, with_more: 5 } }, 2), '3 not listed here (the largest are)')
  assert.equal(moreWords(DATA, 2), '')
})

test('Check it yourself: where a place is seen, and NØMAÐ\'s fingerprint (1.93.0)', () => {
  assert.equal(seenWords({ on: [] }), 'not seen from a machine you log in to')
  assert.equal(seenWords(null), 'not seen from a machine you log in to')
  assert.equal(seenWords({ on: [{ machine: 'ws1', path: '/home/ann' }], more: 0 }), 'on ws1 (/home/ann)')
  assert.equal(seenWords({ on: [{ machine: 'ws1', path: '/home/ann' }, { machine: 'ws2', path: '/home/ann' }], more: 3 }),
    'on ws1 (/home/ann), and 4 more')
  assert.equal(fingerprintWords({ fingerprint: '9da890aa4393' }), "NØMAÐ's: 9da890aa4393…")
  assert.equal(fingerprintWords({ fingerprint: null }), 'NØMAÐ has no fingerprint of it yet')
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ageWords, changeTone, deviceWords, planRow, hasCopy, leftWords, placeName, placeTable, sharedPlaces, summary } from './labCleanup.js'

const D = {
  days: 365,
  places: [
    { server: 'hpc1', path: '/scratch', own: false, bytes: 12e12, unchanged_bytes: 11e12 },
    { server: 'hpc1', path: '/home', own: false, bytes: 2e12, unchanged_bytes: 0.5e12 },
    { server: 'nas1', path: '/mnt/lab', own: true, bytes: 8e12, unchanged_bytes: 6e12 },
  ],
  rows: [
    { person: 'ann', former: true, lab_check: { answer: 'left', said: 'has left the lab' }, own: false, unchanged_bytes: 9e12 },
    { person: 'bo', former: false, lab_check: null, own: false, unchanged_bytes: 2.5e12 },
    { person: 'dee', former: false, left: true, lab_check: { answer: 'left' }, own: false, unchanged_bytes: 0 },
    { person: 'cy', former: false, own: true, unchanged_bytes: 6e12 },
  ],
  own: [{ server: 'nas1', path: '/mnt/lab', available_bytes: 1.5e12 }],
  own_available_bytes: 1.5e12, fits: false, backups: { known: 0 },
}

test('ages in words', () => {
  assert.equal(ageWords(365), 'in a year')
  assert.equal(ageWords(730), 'in 2 years')
  assert.equal(ageWords(180), 'in 180 days')
  assert.equal(ageWords(null), 'in a year')
})

test('the shared places with old data, largest first; the lab\'s own left out', () => {
  assert.deepEqual(sharedPlaces(D).map(placeName), ['hpc1:/scratch', 'hpc1:/home'])
  assert.deepEqual(sharedPlaces({ places: [] }), [])
  assert.deepEqual(sharedPlaces(null), [])
})

test('the sentences at the top, short: no list of places', () => {
  const s = summary(D)
  assert.equal(s.lead, "11.5 TB of your lab's data in shared places hasn't changed in a year.")
  assert.equal(s.left, '1 of the 2 people holding it has left the lab.')
  assert.equal(s.copy, 'NØMAÐ knows of no copy of it.')
  assert.equal(s.room, undefined)
  const one = summary({ ...D, places: [D.places[0]], rows: [D.rows[0]] })
  assert.equal(one.lead, "11.0 TB of your lab's data in shared places hasn't changed in a year.")
  assert.equal(one.left, 'The person holding it has left the lab.')
  const some = summary({ ...D, rows: [{ ...D.rows[0], backup: { system: 'nas1' } }, D.rows[1]] })
  assert.equal(some.copy, 'NØMAÐ knows of a copy of 9.0 TB of it.')
  const all = summary({ ...D, rows: [{ ...D.rows[0], also_in: [{ place: 'nas1:/mnt/lab' }] }, { ...D.rows[1], backup: {} }] })
  assert.equal(all.copy, 'NØMAÐ knows of a copy of all of it.')
})

test('nothing old, or nothing in shared places', () => {
  assert.equal(summary({ days: 365, places: [{ server: 'h', path: '/s', own: false, unchanged_bytes: 0 }] }).none,
    "Nothing of your lab's in shared places is unchanged in a year.")
  assert.equal(summary({ days: 365, places: [] }).none, "NØMAÐ's storage scans find none of your lab's data in shared places.")
  assert.equal(summary({ error: 'busy' }), null)
  assert.equal(summary(null), null)
})

test('the places table: shared places only, largest unchanged first, with their lines and copies', () => {
  const rows = [
    { person: 'ann', server: 'hpc1', path: '/scratch', own: false, bytes: 9e12, unchanged_bytes: 9e12, backup: { system: 'nas1' } },
    { person: 'bo', server: 'hpc1', path: '/scratch', own: false, bytes: 3e12, unchanged_bytes: 2e12 },
    { person: 'bo', server: 'hpc1', path: '/home', own: false, bytes: 2e12, unchanged_bytes: 0.5e12 },
    { person: 'cy', server: 'nas1', path: '/mnt/lab', own: true, bytes: 8e12, unchanged_bytes: 6e12 },
  ]
  const t = placeTable({ ...D, rows })
  assert.deepEqual(t.map((p) => p.key), ['hpc1:/scratch', 'hpc1:/home'])
  assert.deepEqual(t[0].rows.map((r) => r.person), ['ann', 'bo'])
  assert.equal(t[0].copy, 'some')
  assert.equal(t[0].copied, 9e12)
  assert.equal(t[1].copy, 'none')
  assert.equal(placeTable(null).length, 0)
  assert.equal(hasCopy({ also_in: [] }), false)
  assert.equal(hasCopy({ also_in: [{ place: 'x' }] }), true)
})

test('a lab storage device in words', () => {
  const w = deviceWords({ server: 'nas1', available_bytes: 12e12, total_bytes: 50e12, lab_bytes: 4.5e12, people: 3,
                          copies: [{ name: 'nas1', from: 'hpc1:/scratch', at: '2026-12-30', ok: true, late: false },
                                   { name: 'nas1: shared home', from: 'nas0:/home', at: '2026-12-30', ok: false }] })
  assert.equal(w.room, '12.0 TB free of 50.0 TB')
  assert.equal(w.held, "Your lab's people hold 4.5 TB here (3 people).")
  assert.deepEqual(w.copies, ['nas1: copies from hpc1:/scratch every night; last copied 2026-12-30.',
                              'nas1: shared home: copies from nas0:/home every night; last night had a problem (2026-12-30).'])
  assert.deepEqual(deviceWords({ server: 'x' }), { copies: [] })
  // 1.97.0: files inside copies of another server (a shared home's backup) said apart
  assert.equal(deviceWords({ lab_bytes: 131.1e12, own_bytes: 51.6e12, people: 40, in_copies: [{ of: 'nas0', bytes: 79.5e12 }] }).held,
               "Your lab's people hold 51.6 TB of their own here (40 people), and 79.5 TB in the copies of nas0 kept here (backups of their files there).")
  assert.equal(deviceWords({ lab_bytes: 3e12, own_bytes: 0, people: 1, in_copies: [{ of: 'nas0', bytes: 1e12 }, { of: 'nas9', bytes: 2e12 }] }).held,
               "Your lab's people (1 person) have 1.0 TB in the copies of nas0 kept here (backups of their files there) and 2.0 TB in the copies of nas9 kept here (backups of their files there).")
  assert.equal(deviceWords({ lab_bytes: 2e12, in_copies: [{ of: 'nas0', bytes: 0 }] }).held, "Your lab's people hold 2.0 TB here.")
  assert.equal(deviceWords({ available_bytes: 1e12 }).room, '1.0 TB free')
})

test('someone the lab check says has left, still in the group, counts as having left', () => {
  const rows = [{ person: 'ann', left: true, own: false, unchanged_bytes: 1e12 }, { person: 'bo', own: false, unchanged_bytes: 1e12 }]
  assert.equal(summary({ ...D, rows }).left, '1 of the 2 people holding it has left the lab.')
})

test('what the lab check said, for a badge', () => {
  assert.equal(leftWords(D.rows[0]), 'has left the lab')
  assert.equal(leftWords(D.rows[1]), null)
  assert.equal(leftWords({ former: true, lab_check: { answer: 'mine' } }), 'in the lab, not in its group')
  assert.equal(leftWords({ former: true }), 'not in the lab now')
  assert.equal(leftWords({ former: false, lab_check: { answer: 'here' } }), null)
})

test('repeated files: the summary, a line, and machines that did not answer', async () => {
  const { summary, repeatWords, notReached } = await import('./labCleanup.js')
  const T = 1e12
  const d = { days: 365, places: [{ server: 'c1', path: '/scratch', own: false, bytes: 5 * T, unchanged_bytes: 4 * T }],
    rows: [{ person: 'ann', server: 'c1', path: '/scratch', own: false, bytes: 5 * T, unchanged_bytes: 4 * T,
      repeats: { extra_bytes: 2.3 * T, extra_files: 21400, groups: 3900, sharing: true } }] }
  assert.equal(summary(d).repeats, '2.3 TB of it is extra copies of the same files.')
  const w = repeatWords(d.rows[0])
  assert.equal(w.short, '2.3 TB extra copies')
  assert.match(w.words, /21,400 files repeating 3,900/)
  assert.match(w.share, /would free about 2\.3 TB, without changing a file/)
  assert.equal(repeatWords({ repeats: { extra_bytes: 1, extra_files: 1, groups: 1, sharing: false } }).share, null)
  assert.equal(repeatWords({}), null)
  assert.equal(summary({ ...d, rows: [{ ...d.rows[0], repeats: null }] }).repeats, undefined)
  assert.equal(notReached(["ws2: didn't answer in time"]), "A machine didn't answer just now: ws2 (didn't answer in time). A copy it has, if any, isn't listed here.")
  assert.equal(notReached([]), null)
})

test("a plan step's tag says how much it changes", () => {
  assert.equal(changeTone('read only'), 'safe')
  assert.equal(changeTone('changes no file'), 'safe')
  assert.equal(changeTone('adds files'), 'adds')
  assert.equal(changeTone('can be undone'), 'undo')
  assert.equal(changeTone("can't be undone"), 'final')
  assert.equal(changeTone("can't be undone on nas-01"), 'final')
  assert.equal(changeTone(undefined), 'adds')
})

test('a plan step as one line: what, what it frees, how much it changes at most', () => {
  const share = { n: 1, short: 'Share repeated files\' space on hpc1:/scratch', gain: '2.3 TB on hpc1',
                  todo: [{ changes: 'read only' }, { changes: 'changes no file' }] }
  assert.deepEqual(planRow(share), { n: 1, short: "Share repeated files' space on hpc1:/scratch", gain: '2.3 TB on hpc1',
                                     tone: 'safe', change: 'Changes no file' })
  const retire = { n: 2, title: 'nas1: older copy', todo: [{ changes: 'adds files' }, { changes: 'can be undone' },
                                                          { changes: "can't be undone" }] }
  assert.deepEqual([planRow(retire).change, planRow(retire).tone], ['Copies first; removes only at the end', 'later'])
  assert.equal(planRow(retire).short, 'nas1: older copy')
  assert.equal(planRow({ todo: [{ changes: 'read only' }, { changes: "can't be undone" }] }).change, "Its last part can't be undone")
  assert.equal(planRow({ todo: [{ changes: 'adds files' }] }).change, 'Adds files; removes nothing')
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ageWords, leftWords, placeName, sharedPlaces, summary } from './labCleanup.js'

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

test('the sentences at the top', () => {
  const s = summary(D)
  assert.equal(s.lead, "11.5 TB of your lab's data on shared storage hasn't changed in a year: 11.0 TB on hpc1:/scratch, 500.0 GB on hpc1:/home.")
  assert.equal(s.left, '1 of the 2 people holding it has left the lab.')
  assert.equal(s.backup, 'NØMAÐ knows of no backup of it.')
  assert.equal(s.room, "Your lab's own storage (nas1) has 1.5 TB free: not room for all of it.")
  const one = summary({ ...D, places: [D.places[0]], rows: [D.rows[0]], fits: true, own_available_bytes: 20e12 })
  assert.equal(one.lead, "11.0 TB of your lab's data on shared storage hasn't changed in a year, on hpc1:/scratch.")
  assert.equal(one.left, 'The person holding it has left the lab.')
  assert.equal(one.room, "Your lab's own storage (nas1) has 20.0 TB free: room for all of it.")
  const known = summary({ ...D, backups: { known: 2 } })
  assert.equal(known.backup, null)
  const noRoom = summary({ ...D, own: [], own_available_bytes: null, fits: null })
  assert.equal(noRoom.room, undefined)
})

test('nothing old, or nothing on shared storage', () => {
  assert.equal(summary({ days: 365, places: [{ server: 'h', path: '/s', own: false, unchanged_bytes: 0 }] }).none,
    "Nothing of your lab's on shared storage is unchanged in a year.")
  assert.equal(summary({ days: 365, places: [] }).none, "NØMAÐ's storage scans find none of your lab's data on shared storage.")
  assert.equal(summary({ error: 'busy' }), null)
  assert.equal(summary(null), null)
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

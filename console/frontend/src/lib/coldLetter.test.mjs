import { test } from 'node:test'
import assert from 'node:assert/strict'
import { againWords, offersLetter, sentWords, shortDay, splitAddresses, writtenWords } from './coldLetter.js'

test('fix 138: when they were written to, in words', () => {
  assert.equal(shortDay('2026-11-18T15:31:02'), '18 Nov')
  assert.equal(writtenWords(null), '')
  assert.equal(writtenWords({ at: '2026-11-18T15:31:02', by: 'olive', count: 1 }), 'written 18 Nov by olive')
  assert.equal(writtenWords({ at: '2026-12-20T09:00:00', by: 'sam', count: 2 }), 'written twice, last 20 Dec by sam')
  assert.equal(writtenWords({ at: '2026-12-20T09:00:00', by: 'sam', count: 3 }), 'written 3 times, last 20 Dec by sam')
  assert.equal(againWords(null), null)
  assert.equal(againWords({ at: '2026-10-15T09:00:00' }, new Date(2026, 10, 18, 12)),
    'still there 34 days after the last email: write again')
})

test('fix 138: addresses typed, and what was sent', () => {
  assert.deepEqual(splitAddresses('kim@x.edu, pat@x.edu; hpc@x.edu\n'), ['kim@x.edu', 'pat@x.edu', 'hpc@x.edu'])
  assert.deepEqual(splitAddresses(''), [])
  assert.equal(sentWords({ to: ['kim@x.edu'], cc: ['pat@x.edu', 'hpc@x.edu'], cases: ['REQ-0001'] }),
    'Sent to kim@x.edu, copy pat@x.edu and hpc@x.edu. REQ-0001 is now contacted.')
  assert.equal(sentWords({ to: ['kim@x.edu'], cc: [], cases: ['REQ-0001', 'REQ-0002'] }),
    'Sent to kim@x.edu. REQ-0001 and REQ-0002 are now contacted.')
})

test('fix 138: only an unchanged-data line offers Write to them', () => {
  assert.equal(offersLetter({ kind: 'data', says: 'kim holds 15.3 TB ...; 12.5 TB of it unchanged for a year.' }), true)
  assert.equal(offersLetter({ kind: 'data', says: 'kim holds 15.3 TB on fs1.' }), false)
  assert.equal(offersLetter({ kind: 'quota', says: 'unchanged' }), false)
})

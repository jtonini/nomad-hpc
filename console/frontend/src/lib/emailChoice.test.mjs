// node --test src/lib/emailChoice.test.mjs
// The weekly email's setting in words (fix 96).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { choiceWords } from './emailChoice.js'

test('on, off, not started yet, the last one', () => {
  assert.deepEqual(choiceWords({ on: true, every_days: 7, sending: 'people' }),
    { what: 'On: at most once a week, and only when there is something new on this page.', note: '' })
  assert.equal(choiceWords({ on: true, every_days: 14, sending: 'people' }).what,
    'On: at most once every 14 days, and only when there is something new on this page.')
  assert.equal(choiceWords({ on: false, every_days: 7 }).what, 'Off: you get no such emails. This page still shows everything.')
  assert.equal(choiceWords({ on: true, every_days: 7, sending: 'review' }).note,
    'These emails have not started yet; your choice is kept for when they do.')
  assert.equal(choiceWords({ on: true, every_days: 7, sending: 'people', last: '2026-11-09T09:10:00' }).note,
    'The last one: 9 Nov 2026.')
  assert.equal(choiceWords({ on: false, sending: 'people', last: '2026-11-09T09:10:00' }).note, '')
  assert.equal(choiceWords(undefined).what, 'Off: you get no such emails. This page still shows everything.')
})

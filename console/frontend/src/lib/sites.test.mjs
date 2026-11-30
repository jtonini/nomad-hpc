// node --test src/lib/sites.test.mjs
// The Sites page's rows in maintenance, and the old database switcher (fix 94).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { comingBySite, otherSources, syncState } from './sites.js'

const now = { site: 'c1', status: 'now', start: '2026-11-10T14:00:00', until: '2026-11-10T18:00:00' }

test('a site not synced lately reads grey in its window, not red', () => {
  assert.equal(syncState({ hours_since_success: 0.3 }, null), 'ok')
  assert.equal(syncState({ hours_since_success: 3 }, null), 'late')
  assert.equal(syncState({ hours_since_success: 30 }, null), 'down')
  assert.equal(syncState({ hours_since_success: null }, null), 'down')
  assert.equal(syncState({ hours_since_success: 0.2, error: 'ssh: timed out' }, null), 'late')   // as before fix 94
  for (const s of [{ hours_since_success: 3 }, { hours_since_success: 30, error: 'ssh: timed out' }, {}]) {
    assert.equal(syncState(s, now), 'maintenance')
    assert.equal(syncState(s, { ...now, status: 'grace' }), 'maintenance')     // the hour after, coming back
  }
  // still syncing in its window: green is still true
  assert.equal(syncState({ hours_since_success: 0.3 }, now), 'ok')
  // a window still to come changes nothing yet
  assert.equal(syncState({ hours_since_success: 30 }, { ...now, status: 'coming' }), 'down')
  assert.equal(syncState(null, null), 'down')
})

test("each site's next window coming, the soonest", () => {
  const got = comingBySite([
    now,
    { site: 'c1', status: 'coming', start: '2026-11-12T09:00:00' },
    { site: 'c2', status: 'coming', start: '2026-11-14T09:00:00' },
    { site: 'c2', status: 'coming', start: '2026-11-11T09:00:00' },
    { site: 'c3', status: 'grace', start: '2026-11-10T09:00:00' },
    null, { status: 'coming' },
  ])
  assert.deepEqual(Object.keys(got).sort(), ['c1', 'c2'])
  assert.equal(got.c2.start, '2026-11-11T09:00:00')
  assert.deepEqual(comingBySite(undefined), {})
})

test('the old switcher only when it has another database', () => {
  const local = { id: 'local', name: 'Local' }
  assert.equal(otherSources([local], { id: 'local' }), false)
  assert.equal(otherSources([], null), false)
  assert.equal(otherSources(undefined, undefined), false)
  assert.equal(otherSources([local, { id: 'hpc1', name: 'Hpc1', synced: false }], { id: 'local' }), true)
  assert.equal(otherSources([local], { id: 'hpc1' }), true)                    // switched already: to switch back
  assert.equal(otherSources([local, null, {}], { id: '' }), false)
})

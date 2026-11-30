import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bannerLine, bannerWindows, bySite, siteName, tagText, when } from './maintenance.js'

const NOW = '2026-11-10T14:00:00'
const W = [
  { site: 'hub', status: 'coming', start: '2026-11-11T14:00:00', until: '2026-11-11T16:00:00', reason: 'new disk' },
  { site: 'hpc1', status: 'now', start: '2026-11-10T08:00:00', until: '2026-11-12T18:00:00', ends: '2026-11-12T18:00:00', reason: 'OS patches' },
  { site: 'hpc0', status: 'grace', start: '2026-11-10T08:00:00', until: '2026-11-10T13:30:00', ends: '2026-11-10T13:30:00', reason: '' },
  { site: 'hpc1', status: 'coming', start: '2026-11-20T08:00:00', until: '2026-11-20T12:00:00', reason: 'firmware' },
]

test('a time for a person (fix 93)', () => {
  assert.equal(when('2026-11-12T18:00:00', NOW), 'Thu 12 Nov 18:00')
  assert.equal(when('2026-11-10T18:05:00', NOW), '18:05')                 // today: the clock is enough
  assert.equal(when('2026-11-10 18:05', new Date(2026, 10, 10, 9, 0)), '18:05')
  assert.equal(when('2026-11-12T18:00:00'), 'Thu 12 Nov 18:00')
  assert.equal(when('soon'), 'soon')
  assert.equal(when(null), '')
})

test('the window that matters now for each site', () => {
  const by = bySite(W)
  assert.deepEqual(Object.keys(by).sort(), ['hpc0', 'hpc1'])        // coming ones are not "in maintenance"
  assert.equal(by.hpc1.status, 'now')
  assert.deepEqual(bySite(null), {})
  assert.equal(bySite([{ site: 'x', status: 'grace' }, { site: 'x', status: 'now' }]).x.status, 'now')
})

test('in a few words, beside a site', () => {
  assert.equal(tagText(W[1], NOW), 'in maintenance until Thu 12 Nov 18:00 (OS patches)')
  assert.equal(tagText(W[2], NOW), 'maintenance ended 13:30: coming back')
  assert.equal(tagText(W[0], NOW), 'maintenance from Wed 11 Nov 14:00 until Wed 11 Nov 16:00 (new disk)')
  assert.equal(tagText(null, NOW), '')
})

test('the banner: what is, then what is coming', () => {
  assert.deepEqual(bannerWindows(W).map((w) => `${w.site}:${w.status}`),
    ['hpc1:now', 'hpc0:grace', 'hub:coming', 'hpc1:coming'])
  assert.equal(bannerLine(W[1], NOW), 'hpc1 is in maintenance until Thu 12 Nov 18:00: OS patches')
  assert.equal(bannerLine(W[0], NOW), 'This Console (the hub): maintenance from Wed 11 Nov 14:00 until Wed 11 Nov 16:00: new disk')
  assert.equal(bannerLine(W[2], NOW), 'hpc0: its maintenance ended 13:30, and it is coming back')
  assert.deepEqual(bannerWindows([{ site: 'x', status: 'over' }, null]), [])
  assert.equal(siteName('hub'), 'This Console (the hub)')
})

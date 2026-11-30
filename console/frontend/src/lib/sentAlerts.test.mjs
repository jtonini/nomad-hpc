import { test } from 'node:test'
import assert from 'node:assert/strict'
import { lastedWords, linkFor, mailWords, sourceWords, stateWords } from './sentAlerts.js'

test('what nomad sent: how long, how often, where to look (fix 130)', () => {
  assert.equal(sourceWords('clock'), 'CPU clock')
  assert.equal(sourceWords('node_disks'), 'Node disk')
  assert.equal(sourceWords('a_new_one'), 'a new one')
  assert.equal(lastedWords(0), 'one reading')
  assert.equal(lastedWords(30), '30 min')
  assert.equal(lastedWords(150), '2.5 h')
  assert.equal(lastedWords(120), '2 h')
  assert.equal(lastedWords(24480), '17 days')
  assert.equal(stateWords({ now: true, last_seen: '2026-11-16T10:40:00', first_seen: '2026-10-30T10:46:00' }),
    'Still seen Mon 16 10:40, since Fri 30 10:46')
  assert.equal(stateWords({ now: false, last_seen: '2026-11-14T06:40:00', minutes: 30 }), 'Over: Sat 14 06:40, after 30 min')
  assert.equal(stateWords({ last_mail: '2026-11-14T06:40:00' }), 'Last emailed Sat 14 06:40')
  assert.equal(mailWords({ mails: 1, passed: 2, wait_minutes: 60 }),
    'Emailed once; 2 other times it passed within its 60-minute wait')
  assert.equal(mailWords({ mails: 1, passed: 1, wait_minutes: 60 }),
    'Emailed once; one other time it passed within its 60-minute wait')
  assert.equal(mailWords({ mails: 0, passed: 3, wait_minutes: 60 }), 'Not emailed: it passed within its 60-minute wait, 3 times')
  assert.equal(mailWords({ mails: 0, passed: 1 }), 'Not emailed: it passed within its wait, once')
  assert.equal(mailWords({ mails: 0, passed: 0, now: true, wait_minutes: 30 }), 'Not emailed yet: within its 30-minute wait')
  assert.equal(mailWords({ mails: 18 }), 'Emailed 18 times')
  assert.deepEqual(linkFor({ source: 'clock', site: 'hpc1', host: 'cn52' }),
    { to: '/nodes/timeline?site=hpc1&node=cn52', words: "cn52's timeline" })
  assert.deepEqual(linkFor({ source: 'policy_watch' }), { to: '/watch', words: 'Policy watch' })
  assert.equal(linkFor({ source: 'disk', site: 'hpc1', host: 'hpc1' }), null)
})

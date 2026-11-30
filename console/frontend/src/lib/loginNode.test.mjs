// node --test src/lib/loginNode.test.mjs
// A person's heavy use of a login node, in words (fix 95).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { hasFindings, line, parse, recent, size, span, steps, when } from './loginNode.js'

const NOW = new Date(2026, 10, 10, 17, 30)          // Tue 10 Nov 2026, 17:30 local

const f = {
  kind: 'cpu', title: 'A long computation on the login node', site: 'hpc1', host: 'hpc1', program: 'python3',
  command: 'python3 fit.py', started: '2026-11-09T14:10', last_seen: '2026-11-09T15:30', minutes: 80, cores: 1.6,
  memory_gb: null, ongoing: false, also: [],
  better: ['Run it as a job: in the Console, Submit a job; or start a session on a compute node',
    'srun --pty -c 4 --mem=16G --time=4:00:00 bash', 'and run the same command there.'],
}

test('how long, when, how much', () => {
  assert.equal(span(45), '45 min')
  assert.equal(span(80), '1 h 20 min')
  assert.equal(span(180), '3 h')
  assert.equal(span(null), '0 min')
  assert.equal(when('2026-11-10T09:05', NOW), 'today 9:05')
  assert.equal(when('2026-11-09T14:10', NOW), 'yesterday 14:10')
  assert.equal(when('2026-11-02T08:00', NOW), 'Mon 2 Nov 8:00')
  assert.equal(when('soon', NOW), 'soon')
  assert.equal(parse('x'), null)
  assert.equal(size(f), '1.6 cores')
  assert.equal(size({ cores: 1 }), '1 core')
  assert.equal(size({ cores: 4.2, memory_gb: 40 }), '4.2 cores, 40 GB')
  assert.equal(size({}), '')
})

test("a finding's line", () => {
  assert.equal(line(f, NOW), 'python3 on hpc1, yesterday 14:10, for 1 h 20 min (1.6 cores)')
  assert.equal(line({ ...f, program: '', cores: null, memory_gb: 40, ongoing: true }, NOW),
    'your programs on hpc1, yesterday 14:10, for 1 h 20 min (40 GB), still going at the last reading')
})

test('the better way: sentences and commands to copy', () => {
  assert.deepEqual(steps(f).map((s) => s.command), [false, true, false])
  assert.equal(steps({ better: ['sbatch --time=2:00:00 --wrap "tar czf r.tar.gz r/"'] })[0].command, true)
  assert.deepEqual(steps({}), [])
})

test('Home mentions only the last week', () => {
  const old = { ...f, last_seen: '2026-11-01T10:00' }
  const summary = { days: 30, findings: [f, old], more: 0 }
  assert.deepEqual(recent(summary, NOW).map((x) => x.last_seen), ['2026-11-09T15:30'])
  assert.deepEqual(recent(null, NOW), [])
  assert.equal(hasFindings(summary), true)
  assert.equal(hasFindings({ findings: [] }), false)
  assert.equal(hasFindings(undefined), false)
})

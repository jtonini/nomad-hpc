import { test } from 'node:test'
import assert from 'node:assert/strict'
import { answerOf, commandText, fitting, reasonProblem, stateWords, whatHappens } from './nodeActions.js'

test("a node's reason: nomad's own rule (fix 85)", () => {
  assert.equal(reasonProblem('disk errors on sda'), null)
  assert.equal(reasonProblem("São Paulo's fans"), null)
  assert.equal(reasonProblem('  '), 'Say why.')
  assert.equal(reasonProblem('x'.repeat(200)), null)
  assert.match(reasonProblem('x'.repeat(201)), /200/)
  for (const bad of ['a\nb', 'a\tb', 'a‮b', 'a b', 'a​b']) assert.match(reasonProblem(bad), /One line/)
  assert.match(reasonProblem('say "no"'), /Without/)
  assert.match(reasonProblem('a\\b'), /Without/)
})

test('which fit the node as last collected', () => {
  assert.deepEqual(fitting('MIXED'), { drain: true, resume: false })
  assert.deepEqual(fitting('IDLE+DRAIN'), { drain: false, resume: true })
  assert.deepEqual(fitting('mixed+drain'), { drain: false, resume: true })
  assert.deepEqual(fitting('DOWN*'), { drain: true, resume: true })
  assert.deepEqual(fitting(''), { drain: true, resume: true })
})

test("the site's answer", () => {
  const a = answerOf({ output: '{\n "ok": true, "what": "drain", "node": "n1"}\n' })
  assert.equal(a.ok, true)
  assert.match(answerOf({ error: "no action called 'node.drain'", site: 'hpc0' }).error, /hpc0 has a nomad older than 1\.31/)
  assert.equal(answerOf({ error: 'busy: another action is running here' }).error, 'busy: another action is running here')
  assert.equal(answerOf({ output: '', errors: 'Traceback\nboom\n', exit_code: 1 }).error, 'boom')
  assert.equal(answerOf({ output: 'not json', exit_code: 2 }).error, 'not json')
  assert.match(answerOf({ timed_out: true }).error, /in time/)
  assert.match(answerOf(null).error, /No answer/)
})

test('the command as it would be typed', () => {
  assert.equal(commandText(['/usr/bin/sudo', '-n', '-u', 'slurm', '/usr/bin/scontrol', 'update', 'NodeName=n1',
    'State=DRAIN', "Reason=it's the disk (jt via nomad)"]),
  "/usr/bin/sudo -n -u slurm /usr/bin/scontrol update NodeName=n1 State=DRAIN 'Reason=it'\\''s the disk (jt via nomad)'")
})

test('the state and what happens, in words', () => {
  assert.equal(stateWords({ base: 'MIXED', flags: ['DRAIN'] }), 'draining, its jobs still running')
  assert.equal(stateWords({ base: 'IDLE', flags: ['DRAIN'] }), 'drained')
  assert.equal(stateWords({ base: 'DOWN', flags: ['NOT_RESPONDING'] }), 'down, not responding')
  assert.equal(stateWords({ base: 'IDLE', flags: [] }), 'idle')
  assert.equal(whatHappens({ what: 'drain', node: 'n1', jobs_running: 3 }), 'No new job starts on n1; the 3 jobs running there run to the end.')
  assert.equal(whatHappens({ what: 'drain', node: 'n1', jobs_running: 1 }), 'No new job starts on n1; the job running there runs to the end.')
  assert.equal(whatHappens({ what: 'drain', node: 'n1', jobs_running: 0 }), 'No new job starts on n1; nothing runs there now.')
  assert.equal(whatHappens({ what: 'resume', node: 'n1', before: { reason: 'disk' } }), 'n1 takes jobs again, and its reason goes.')
})

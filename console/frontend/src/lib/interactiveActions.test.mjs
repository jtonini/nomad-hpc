import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  answerOf, clearParams, countProblem, hoursProblem, idleWords, issueSessions, keyOf, liveIndex, liveWords,
  needsCount, readiness, sentence, serviceWords, sortedForAction, staleWords, stopParams, verbOf, waitFor,
} from './interactiveActions.js'

const CATALOG = {
  available: true, nomad_version: '1.43.0', targets: { hub: true, sites: ['hpc1', 'interactive1'] },
  catalog: ['interactive.sessions', 'interactive.stop', 'interactive.clear', 'interactive.restart', 'node.drain']
    .map((name) => ({ name, timeout: name === 'interactive.clear' ? 900 : 60 })),
}

test('ready only with nomad 1.43 and a site with an agent (fix 104)', () => {
  const r = readiness(CATALOG, 'interactive1')
  assert.equal(r.ok, true)
  assert.equal(waitFor(r, 'interactive.clear'), 930000)
  assert.equal(readiness(CATALOG, 'hpc0').ok, false)
  assert.match(readiness(CATALOG, 'hpc0').why, /isn't one of the hub's sites/)
  assert.match(readiness({ ...CATALOG, nomad_version: '1.42.0', catalog: [] }, 'interactive1').why, /1\.43\.0/)
  assert.equal(readiness(null, 'interactive1').ok, false)
  assert.equal(readiness(CATALOG, null).ok, false)
})

test("the server's answer", () => {
  assert.deepEqual(answerOf({ output: '{"ok": true, "does": "x"}' }), { ok: true, does: 'x' })
  assert.match(answerOf({ error: "no action called 'interactive.stop'", site: 'interactive1' }).error, /older than 1\.43/)
  assert.equal(answerOf({ timed_out: true }).error, 'The server did not answer in time.')
  assert.equal(answerOf({ errors: 'one\ntwo\n', exit_code: 1 }).error, 'two')
})

test('sessions, collected or live, and what the look says of them', () => {
  const collected = { user: 'ann', session_type: 'RStudio', pid: 4101, start_time: '2026-11-10T08:00:00' }
  const live = { user: 'ann', kind: 'RStudio', pid: 4101, started: '2026-11-10T08:00:00', idle_hours: 28.0 }
  assert.equal(keyOf(collected), keyOf(live))
  assert.equal(verbOf(collected), 'Suspend')
  assert.equal(verbOf({ kind: 'Jupyter Server' }), 'Stop')
  const index = liveIndex({ sessions: [live] })
  assert.equal(liveWords(collected, index), 'idle 28 h')
  assert.equal(liveWords({ ...collected, pid: 1 }, index), 'ended since')
  assert.equal(liveWords(collected, null), null)
  assert.deepEqual(stopParams(collected), { person: 'ann', pid: 4101, started: '2026-11-10T08:00:00' })
  assert.equal(idleWords(null), 'idle: not known yet')
  assert.equal(idleWords(0.4), 'busy within the hour')
  assert.equal(idleWords(100), 'idle 4 days')
  assert.equal(idleWords(5.2, true), 'idle 5 h or more')
  assert.equal(idleWords(0.3, true), 'watched under an hour')
})

test('services, hours and the count a JupyterHub restart needs', () => {
  assert.equal(serviceWords({ unit: 'jupyterhub', found: true, state: 'active', since: 'Thu 06:00' }), 'running since Thu 06:00')
  assert.equal(serviceWords({ unit: 'jupyterhub', found: false }), 'no jupyterhub here')
  assert.equal(serviceWords({ unit: 'x', found: true, state: 'failed' }), 'failed')
  assert.deepEqual(clearParams('48'), { hours: 48, kind: 'all' })
  assert.equal(hoursProblem('24'), null)
  assert.match(hoursProblem('0'), /Between/)
  assert.match(hoursProblem('2.5'), /whole/)
  assert.equal(needsCount({ service: 'jupyter', stops_servers: true, asks: 12 }), true)
  assert.equal(needsCount({ service: 'jupyter', stops_servers: false, asks: 12 }), false)
  assert.equal(needsCount({ service: 'jupyter', stops_servers: null, asks: 3 }), true)   // couldn't tell: as if it does
  assert.equal(needsCount({ service: 'rstudio', asks: 3 }), false)
  assert.equal(countProblem('12', 12), null)
  assert.equal(countProblem('11', 12), "That isn't 12.")
  assert.equal(countProblem('', 12), 'Type 12 to say so.')
})

test('which sessions an issue is about, in the order to act on them', () => {
  const s = (user, pid, extra) => ({ user, pid, start_time: `t${pid}`, session_type: 'RStudio', mem_mb: pid, ...extra })
  const data = {
    sessions: [s('ann', 1, { is_idle: true }), s('ann', 2, { is_idle: false }), s('bob', 3, { is_idle: true })],
    alerts: { stale_sessions: [s('bob', 3)], memory_hogs: [s('ann', 1), s('ann', 2)], idle_session_hogs: [{ user: 'ann' }] },
  }
  assert.deepEqual(issueSessions('idle', data).map((x) => x.pid), [1])
  assert.deepEqual(issueSessions('stale', data).map((x) => x.pid), [3])
  assert.deepEqual(sortedForAction(issueSessions('memory', data), null, 'memory').map((x) => x.pid), [2, 1])
  const index = liveIndex({ sessions: [{ pid: 1, started: 't1', idle_hours: 5 }, { pid: 2, started: 't2', idle_hours: 50 }] })
  assert.deepEqual(sortedForAction(data.sessions, index, 'stale').map((x) => x.pid), [2, 1, 3])
  assert.equal(staleWords([{ kind: 'RStudio' }, { kind: 'Jupyter Server' }, { kind: 'Jupyter Server' }]),
    '1 RStudio session and 2 Jupyter servers')
})

test('nomad\'s words, as a sentence', () => {
  assert.equal(sentence('the hub restarts'), 'The hub restarts.')
  assert.equal(sentence('Stopped.'), 'Stopped.')
  assert.equal(sentence(null), '')
})

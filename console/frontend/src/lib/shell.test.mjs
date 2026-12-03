import { test } from 'node:test'
import assert from 'node:assert/strict'
import { PHONE_KEYS, STATES, detailOf, stateOf, timeLeft, withCtrl, wsUrl } from './shell.js'

test('each state has words, not only a colour', () => {
  for (const [name, s] of Object.entries(STATES)) {
    assert.ok(s.label && s.help && ['ok', 'warn', 'bad', 'muted'].includes(s.tone), name)
  }
  assert.equal(stateOf({ state: 'ready' }).label, 'Ready')
  assert.equal(stateOf({ state: 'host_key_changed' }).tone, 'bad')
  assert.equal(stateOf({ state: 'something new' }).label, 'No answer')
  assert.equal(stateOf(null), null)
})

test('through a jump, the hub can only ask the jump', () => {
  const ok = stateOf({ state: 'unknown', jump: 'ready', jump_at: 'admin@labhead1' })
  assert.equal(ok.label, 'admin@labhead1: ready')
  assert.equal(ok.tone, 'muted')                       // not "ready": the machine itself wasn't asked
  assert.match(ok.help, /answers when a shell opens/)
  const no = stateOf({ state: 'unknown', jump: 'not_set_up', jump_at: 'admin@labhead1' })
  assert.equal(no.label, 'admin@labhead1: not set up')
  assert.equal(no.tone, 'warn')
})

test('time left', () => {
  assert.equal(timeLeft(4 * 3600 * 1000), '4 h')
  assert.equal(timeLeft((3 * 60 + 12) * 60000 + 5000), '3 h 12 min')
  assert.equal(timeLeft(8 * 60000), '8 min')
  assert.equal(timeLeft(30000), 'less than a minute')
  assert.equal(timeLeft(0), 'no time')
  assert.equal(timeLeft(NaN), 'no time')
})

test('Ctrl and the keys a phone lacks', () => {
  assert.equal(withCtrl('c'), '\x03')
  assert.equal(withCtrl('C'), '\x03')
  assert.equal(withCtrl('d'), '\x04')
  assert.equal(withCtrl('['), '\x1b')
  assert.equal(withCtrl('?'), '\x7f')
  assert.equal(withCtrl('1'), '1')
  assert.equal(withCtrl('ab'), 'ab')                    // a paste goes as it is
  assert.equal(PHONE_KEYS.find((k) => k.label === 'Esc').send, '\x1b')
  assert.equal(PHONE_KEYS.find((k) => k.label === '↑').send, '\x1b[A')
  assert.ok(PHONE_KEYS.every((k) => k.name))
})

test('the terminal connects on the page\'s own address', () => {
  assert.equal(wsUrl({ protocol: 'https:', host: 'console.example.edu' }), 'wss://console.example.edu/api/admin/shell/ws')
  assert.equal(wsUrl({ protocol: 'http:', host: '127.0.0.1:8000' }), 'ws://127.0.0.1:8000/api/admin/shell/ws')
})

test('what a refusal says', () => {
  assert.deepEqual(detailOf({ detail: 'That isn\'t your password.' }, 403), { text: 'That isn\'t your password.' })
  assert.deepEqual(detailOf({ detail: { code: 'key_locked_with_previous', text: 'Type the previous one.' } }, 409),
    { text: 'Type the previous one.', code: 'key_locked_with_previous' })
  assert.deepEqual(detailOf(null, 502), { text: 'The Console answered 502.' })
})

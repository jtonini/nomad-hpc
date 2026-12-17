import assert from 'node:assert/strict'
import { test } from 'node:test'
import { demoWords, setupWords, tunnel } from './app.js'

test("the app's parts, in words (1.86.0)", () => {
  assert.equal(demoWords({ state: 'ready', url: 'http://localhost:8800/' }), 'The demo is running.')
  assert.match(demoWords({ state: 'starting' }), /about a minute/)
  assert.equal(demoWords(null), '')
  assert.equal(setupWords({ state: 'ready' }), 'The setup is open in its own tab.')
  assert.equal(setupWords({ state: 'stopped' }), 'The setup has finished.')
  assert.equal(tunnel('pat', 'labws1'), 'ssh -N -L 8000:localhost:8000 pat@labws1')
  assert.equal(tunnel('', ''), 'ssh -N -L 8000:localhost:8000 you@labmachine')
})

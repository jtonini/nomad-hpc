import assert from 'node:assert/strict'
import { test } from 'node:test'
import { here, kept, route } from './base.js'

test('the pages under /demo (1.87.0)', () => {
  assert.equal(here('/settings', '/demo'), '/demo/settings')
  assert.equal(here('/demo/settings', '/demo'), '/demo/settings')
  assert.equal(here('/demo', '/demo'), '/demo')
  assert.equal(here('//evil.example/x', '/demo'), '//evil.example/x')
  assert.equal(here('https://example.org/', '/demo'), 'https://example.org/')
  assert.equal(here('/settings', ''), '/settings')
  assert.equal(route('/demo/display', '/demo'), '/display')
  assert.equal(route('/demo', '/demo'), '/')
  assert.equal(route('/display', ''), '/display')
  assert.equal(kept('nomad_token', '/demo'), 'demo:nomad_token')
  assert.equal(kept('theme', '/demo'), 'theme')
  assert.equal(kept('nomad_token', ''), 'nomad_token')
})

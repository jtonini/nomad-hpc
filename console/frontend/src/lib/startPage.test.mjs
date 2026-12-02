import { test } from 'node:test'
import assert from 'node:assert/strict'
import { setSiteStart, startKnown, startPath } from './startPage.js'

test('everyone but staff starts on Home', () => {
  assert.equal(startPath(false, '/dashboard'), '/home')
  assert.equal(startPath(false), '/home')
})

test("staff start where the site says, Overview until it's known", () => {
  assert.equal(startKnown(), false)
  assert.equal(startPath(true), '/dashboard')
  setSiteStart('home')
  assert.equal(startKnown(), true)
  assert.equal(startPath(true), '/home')
  setSiteStart('overview')
  assert.equal(startPath(true), '/dashboard')
  setSiteStart(undefined)                      // /api/branding didn't answer, or an older hub
  assert.equal(startPath(true), '/dashboard')
  setSiteStart('somewhere')
  assert.equal(startPath(true), '/dashboard')
})

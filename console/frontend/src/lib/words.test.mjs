import test from 'node:test'
import assert from 'node:assert/strict'
import { DEFAULT_WORDS, cap, onWords, plural, setSiteWords, words } from './words.js'

test('the defaults name no institution (fix 152)', () => {
  assert.deepEqual(words(), { username: 'username', staff: 'Research Computing staff' })
  assert.equal(cap(words().username), 'Username')
  assert.equal(plural(words().username), 'usernames')
})

test("a site's own words, from nomad.toml, and back to the defaults", () => {
  let told = 0
  const off = onWords(() => { told += 1 })
  setSiteWords({ username: 'NetID', staff: '  the HPC\n team ' })
  assert.deepEqual(words(), { username: 'NetID', staff: 'the HPC team' })
  assert.equal(cap('NetID'), 'NetID')
  assert.equal(plural('NetID'), 'NetIDs')
  setSiteWords({ username: 'NetID', staff: 'the HPC team' })
  assert.equal(told, 1)                                  // the same words: nobody told again
  setSiteWords({ username: 42, staff: 'x'.repeat(90) })
  assert.equal(words().username, 'username')
  assert.equal(words().staff.length, 40)
  setSiteWords(null)
  assert.deepEqual(words(), { ...DEFAULT_WORDS })
  off()
})

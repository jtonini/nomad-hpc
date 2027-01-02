import { test } from 'node:test'
import assert from 'node:assert/strict'
import { allOf, countPicks, lastWords, pickedWords, picksOf, samePicks, savedWords, statusWords, toggled } from './nasCopies.js'

const COPY = {
  site: 'hpc1', nas: 'nas1', at: '23:40', until_chosen: 'nothing', chose: false,
  roots: [
    { root: '/home', has_files: true, files: false, folders: [
      { id: '@aaa', name: 'ann', owner: 'ann', chosen: false },
      { id: '@bbb', name: 'bo', owner: 'bo', chosen: true }] },
    { root: '/gone', error: 'not listed', folders: [] }],
}

test('the page starts from what the gate says is chosen', () => {
  assert.deepEqual(picksOf(COPY), { '/home': { files: false, folders: ['@bbb'] } })
  assert.equal(countPicks(picksOf(COPY)), 1)
})

test('ticking and unticking', () => {
  let p = picksOf(COPY)
  p = toggled(p, '/home', '@aaa', true)
  assert.deepEqual(p['/home'].folders, ['@aaa', '@bbb'])
  p = toggled(p, '/home', '@files', true)
  assert.equal(p['/home'].files, true)
  assert.equal(countPicks(p), 3)
  p = toggled(p, '/home', '@bbb', false)
  assert.deepEqual(p['/home'].folders, ['@aaa'])
  assert.equal(samePicks(p, picksOf(COPY)), false)
  assert.equal(samePicks(toggled(toggled(p, '/home', '@bbb', true), '/home', '@aaa', false), { '/home': { files: true, folders: ['@bbb'] } }), true)
  assert.deepEqual(allOf(p, COPY.roots[0], true)['/home'], { files: true, folders: ['@aaa', '@bbb'] })
  assert.deepEqual(allOf(p, COPY.roots[0], false)['/home'], { files: false, folders: [] })
})

test('what the page says', () => {
  assert.match(statusWords(COPY, picksOf(COPY), false), /^Nothing is copied yet/)
  assert.match(statusWords({ ...COPY, until_chosen: 'everything' }, {}, false), /^Everything here is copied until you choose/)
  assert.equal(statusWords({ ...COPY, chose: true }, picksOf(COPY), false), 'Your choice: 1 folder, copied every night.')
  assert.equal(statusWords({ ...COPY, chose: true }, {}, false), 'Your choice: nothing is copied.')
  assert.equal(statusWords(COPY, { '/home': { files: false, folders: ['@a', '@b'] } }, true),
               'Not saved yet: from tonight, 2 folders would be copied. Save to keep it.')
  assert.equal(pickedWords({ '/a': { files: true, folders: ['@a', '@b', '@c'] } }), '3 folders and the loose files')
  assert.equal(pickedWords({ '/a': { files: true, folders: [] } }), 'the loose files')
  assert.equal(pickedWords({}), 'nothing')
  assert.equal(lastWords(null), 'not yet')
  assert.equal(lastWords({ at: 'T', ok: false }), 'not copied, T')
  assert.equal(savedWords({ '/a': { files: false, folders: ['@a', '@b'] } }, '23:40'), 'Saved. Tonight\u2019s copy, at 23:40, takes 2 folders.')
  assert.match(savedWords({}, '23:40', true), /takes nothing\. \(The demo keeps/)
})

test('folders copied once (1.98.0) stay once through ticks, and say so', async () => {
  const { onceWords } = await import('./nasCopies.js')
  const copy = { roots: [{ root: '/home', has_files: false, folders: [
    { id: '@aaa', name: 'ann', chosen: true, once: '2027-01-02T10:00:00' },
    { id: '@bbb', name: 'bo', chosen: true }] }] }
  const p = picksOf(copy)
  assert.deepEqual(p['/home'], { files: false, folders: ['@aaa', '@bbb'], once: ['@aaa'] })
  assert.deepEqual(toggled(p, '/home', '@bbb', false)['/home'], { files: false, folders: ['@aaa'], once: ['@aaa'] })
  assert.deepEqual(toggled(p, '/home', '@aaa', false)['/home'], { files: false, folders: ['@bbb'] })
  assert.equal(samePicks(p, { '/home': { files: false, folders: ['@aaa', '@bbb'] } }), false)
  assert.deepEqual(allOf(p, copy.roots[0], true)['/home'].once, ['@aaa'])
  assert.equal(onceWords({ once: 'x' }), "copied once: the next night's copy takes it")
  assert.equal(onceWords({ once: 'x', once_done: '2 Jan' }), 'copied once, 2 Jan; not updated since')
  assert.equal(onceWords({}), '')
})

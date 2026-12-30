import { test } from 'node:test'
import assert from 'node:assert/strict'
import { destinationsFor, entrySize, roomWords, withAdded } from './moves.js'

const copies = [
  { site: 'hpc1', nas: 'nas1', on: 'fs1:/scratch', roots: [
    { root: '/scratch', files: false, has_files: false, folders: [
      { id: '@a', name: 'ann', owner: 'ann', chosen: false }, { id: '@b', name: 'bo', owner: 'bo', chosen: true },
      { id: '@c', name: 'cy', owner: 'cy', chosen: false }] }] },
  { site: 'hpc1', nas: 'nas9', on: 'fs1:/scratch', roots: [{ root: '/scratch', folders: [{ id: '@a', name: 'ann' }] }] },
  { site: 'hpc1', nas: 'nas1', on: 'fs1:/home', roots: [{ root: '/home', folders: [{ id: '@h', name: 'ann' }] }] },
]
const row = { person: 'ann', server: 'fs1', path: '/scratch', folders: ['ann'] }

test('where a line can go: copies of its place, on the lab\'s devices, with its folders', () => {
  const d = destinationsFor(row, copies, [{ server: 'nas1' }])
  assert.equal(d.length, 1)
  assert.equal(d[0].copy.nas, 'nas1')
  assert.deepEqual(d[0].entries, [{ id: '@a', name: 'ann', sub: null, top: null, chosen: false }])
  assert.equal(destinationsFor(row, copies, []).length, 2)                     // no devices listed: every copy of it
  assert.equal(destinationsFor({ ...row, folders: ['zed'] }, copies).length, 0)
  assert.equal(destinationsFor(null, copies).length, 0)
  assert.equal(destinationsFor({ ...row, path: '/home' }, copies, [{ server: 'nas1' }]).length, 1)   // fs1:/home's own copy
  assert.equal(destinationsFor(row, copies, [{ server: 'nas5' }]).length, 0)                        // none lands on the lab's devices
})

test('a move adds its folders to what the copy takes now', () => {
  const p = withAdded(copies[0], '/scratch', ['@a'])
  assert.deepEqual(p['/scratch'].folders, ['@a', '@b'])
  assert.equal(p['/scratch'].files, false)
  assert.deepEqual(withAdded(copies[0], '/scratch', ['@b'])['/scratch'].folders, ['@b'])
})

test('the room there, in words', () => {
  const fmt = (b) => `${b / 1e12} TB`
  assert.deepEqual(roomWords(2e12, 5e12, fmt), { bytes: 2e12, fits: true, words: '2 TB to copy; 3 TB would be left free there.' })
  assert.equal(roomWords(6e12, 5e12, fmt).fits, false)
  assert.equal(roomWords(6e12, 5e12, fmt).words, '6 TB to copy, but only 5 TB is free there: pick fewer folders.')
  assert.equal(roomWords(1e12, null, fmt).fits, null)
})

test('a copy set up deeper offers the folders inside the line\'s folder', () => {
  const row = { server: 'fs1', path: '/scratch', folders: ['ann'], folder_bytes: { ann: 900 } }
  const copies = [
    { site: 'hpc1', nas: 'nas1', on: 'fs1:/scratch', lead: 'pi1', roots: [
      { root: '/scratch/ann', folders: [{ id: '@a', name: 'runs', chosen: false }, { id: '@b', name: 'old', chosen: true }] },
      { root: '/scratch/ann/deeper', folders: [{ id: '@c', name: 'x', chosen: false }] },
      { root: '/scratch/bo', folders: [{ id: '@d', name: 'y', chosen: false }] }] },
  ]
  const [d] = destinationsFor(row, copies, [{ server: 'nas1' }])
  assert.equal(d.top, 'ann')
  assert.deepEqual(d.entries.map((e) => [e.name, e.chosen]), [['ann/runs', false], ['ann/old', true]])
  assert.equal(destinationsFor(row, copies, [{ server: 'nas1' }]).length, 1)   // not two levels down, not bo's
  const inside = { tops: [{ top: 'ann', folders: [{ folder: 'runs', bytes: 700 }, { folder: 'old', bytes: 200 }] }] }
  assert.equal(entrySize(d.entries[0], row, inside), 700)
  assert.equal(entrySize({ name: 'ann', top: null }, row, null), 900)
  assert.equal(entrySize(d.entries[1], row, null), null)
})

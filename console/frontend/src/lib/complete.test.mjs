import { test } from 'node:test'
import assert from 'node:assert/strict'
import { completeFrom, completePath, isFinishingTab } from './complete.js'

test('one name fits: it is finished', () => {
  assert.deepEqual(completeFrom(['basic', 'gpu', 'large'], 'gp'), { value: 'gpu' })
  assert.deepEqual(completeFrom(['Smith Lab', 'Ames Lab'], 'sm'), { value: 'Smith Lab' })
})

test('several fit: as far as they share, and the names to pick from', () => {
  const r = completeFrom(['lab-a', 'lab-b', 'large'], 'la')
  assert.equal(r.value, undefined)
  assert.deepEqual(r.choices.map((c) => c.label), ['lab-a', 'lab-b', 'large'])
  const s = completeFrom(['lab-a', 'lab-b', 'large'], 'lab')
  assert.equal(s.value, 'lab-')
  assert.deepEqual(s.choices.map((c) => c.value), ['lab-a', 'lab-b'])
})

test('a word inside a name fits when nothing starts so', () => {
  assert.deepEqual(completeFrom(['Robin Ames', 'Kim Lee'], 'ame'), { value: 'Robin Ames' })
  const r = completeFrom(['Robin Ames', 'Ames Lab', 'Kim Lee'], 'lee')
  assert.deepEqual(r, { value: 'Kim Lee' })
})

test('none fits, or nothing typed: said', () => {
  assert.match(completeFrom(['basic'], 'zz').note, /Nothing here starts with “zz”/)
  assert.match(completeFrom([], 'a').note, /Nothing here/)
})

test('a box that takes several: the last one is finished, the rest kept', () => {
  assert.deepEqual(completeFrom(['kim', 'lee', 'leon'], 'kim, le', { many: true }).choices.map((c) => c.value),
    ['kim, lee', 'kim, leon'])
  assert.deepEqual(completeFrom(['kim', 'lee', 'leon'], 'kim, lee', { many: true }), { value: 'kim, lee' })
  assert.deepEqual(completeFrom(['kim', 'lee', 'leon'], 'kim, leo', { many: true }), { value: 'kim, leon' })
  assert.deepEqual(completeFrom(['kim', 'lee'], 'lee k', { many: true }), { value: 'lee kim' })
})

test('the same name twice, or blanks, count once', () => {
  assert.deepEqual(completeFrom(['gpu', 'gpu', '', null], 'g'), { value: 'gpu' })
})

const tree = {
  '/': ['home', 'scratch'], '/scratch': ['kim', 'lab-a', 'lab-b'], '/home/kim': ['data', 'runs', '.cache'],
}
const read = async (dir) => (dir in tree
  ? { ok: true, dir, entries: [...tree[dir].map((name) => ({ name, kind: 'folder' })), { name: 'notes.txt', kind: 'file' }] }
  : { ok: false, error: 'There is no folder by that name there.' })

test('a path: one folder fits, finished with a slash', async () => {
  assert.deepEqual(await completePath('/scr', '/home/kim', '/home/kim', read), { value: '/scratch/' })
  assert.deepEqual(await completePath('~/ru', '/', '/home/kim', read), { value: '~/runs/' })
})

test('a path: several fit, files and hidden folders left out', async () => {
  const r = await completePath('/scratch/lab', '/', '/home/kim', read)
  assert.equal(r.value, '/scratch/lab-')
  assert.deepEqual(r.choices.map((c) => c.value), ['/scratch/lab-a/', '/scratch/lab-b/'])
  const h = await completePath('~/', '/', '/home/kim', read)
  assert.deepEqual(h.choices.map((c) => c.label), ['data', 'runs'])
})

test('a path: none fits, or the folder can\'t be read', async () => {
  assert.match((await completePath('/scratch/zz', '/', '/home/kim', read)).note, /No folder in \/scratch starts with “zz”/)
  const r = await completePath('/nope/x', '/', '/home/kim', read)
  assert.equal(r.error, true)
  assert.match(r.note, /^\/nope: There is no folder/)
})

test('Tab finishes only with something typed and the caret at its end', () => {
  const key = (value, at = value.length, more = {}) => ({ key: 'Tab', currentTarget: { value, selectionStart: at, selectionEnd: at }, ...more })
  assert.equal(isFinishingTab(key('/scr')), true)
  assert.equal(isFinishingTab(key('')), false)
  assert.equal(isFinishingTab(key('/scr', 2)), false)
  assert.equal(isFinishingTab(key('/scr', 4, { shiftKey: true })), false)
  assert.equal(isFinishingTab({ ...key('/scr'), key: 'Enter' }), false)
})

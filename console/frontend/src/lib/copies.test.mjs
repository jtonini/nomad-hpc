import { test } from 'node:test'
import assert from 'node:assert/strict'
import { canStartAgain, copyProgress, copyState, copyTitle, leftOutWords, nameOf, pollEvery } from './copies.js'
import { treeFromPicked, walkEntries } from './upload.js'

const base = { id: 1, from_site: 'ws-kim', from_path: '/home/kim/project', kind: 'folder', to_site: 'c1',
  to_dir: '/home/kim', to_name: 'project', files_total: 14, bytes_total: 4e9, files_done: 3, bytes_done: 1.2e9 }

test('fix 139: a copy said in words', () => {
  assert.equal(nameOf('/home/kim/project/'), 'project')
  assert.equal(copyTitle(base), 'project → c1: /home/kim')
  assert.equal(copyTitle({ ...base, to_name: 'project (2)' }), 'project → c1: /home/kim (as project (2))')
  assert.equal(copyProgress(base, false), '3 of 14 files, 1.2 GB of 4.0 GB')
  assert.equal(copyProgress({ ...base, kind: 'file', files_total: 1, files_done: 0, bytes_total: 2e6, bytes_done: 1e6 }, false),
               '1.0 MB of 2.0 MB')
  assert.equal(copyState({ ...base, state: 'queued' }), 'Waiting to start')
  assert.equal(copyState({ ...base, state: 'copying', files_total: 0, bytes_total: 0 }), 'Looking at what to copy on ws-kim')
  assert.match(copyState({ ...base, state: 'copying', current: 'inputs/a.dat' }, false), /^Copying: 3 of 14 files.* · inputs\/a\.dat$/)
  assert.equal(copyState({ ...base, state: 'done', files_done: 12, files_skipped: 2, bytes_done: 3.5e9 }, false),
               'Copied: 12 files, 3.5 GB (2 files there already, left as they were)')
  assert.equal(copyState({ ...base, state: 'done', files_done: 13, files_failed: 1, folders_failed: 1, bytes_done: 0 }),
               'Copied: 13 files (1 file not copied; 1 folder not made)')
  assert.equal(copyState({ ...base, kind: 'file', state: 'done', files_done: 1, files_total: 1, bytes_done: 5 }, false),
               'Copied: 5 bytes')
  assert.equal(copyState({ ...base, state: 'done', files_done: 0, files_total: 2, files_skipped: 2 }),
               'Nothing copied (2 files there already, left as they were)')
  assert.equal(copyState({ ...base, state: 'failed', error: 'c1 doesn\'t answer' }), 'Stopped: c1 doesn\'t answer')
  assert.equal(copyState({ ...base, state: 'cancelled', files_done: 0 }), 'Stopped')
  assert.equal(leftOutWords({ hidden: 2, links: 1 }), 'Left out, as My files always does: 2 hidden files or folders, 1 link.')
  assert.equal(leftOutWords({}), '')
})

test('fix 139: what can be started again, and how often the page asks', () => {
  assert.ok(canStartAgain({ state: 'failed' }) && canStartAgain({ state: 'cancelled' }))
  assert.ok(canStartAgain({ state: 'done', files_failed: 1 }) && !canStartAgain({ state: 'done', files_failed: 0 }))
  assert.ok(!canStartAgain({ state: 'copying' }))
  assert.equal(pollEvery([{ going: true }]), 2000)
  assert.equal(pollEvery([{ going: false }]), 30000)
})

// a folder as the browser hands it over: entries, read a batch at a time
const fileEntry = (name, body = 'x') => ({ name, isFile: true, isDirectory: false,
  file: (ok) => ok({ name, size: body.length, body }) })
const folderEntry = (name, inside, batch = 2) => ({
  name, isFile: false, isDirectory: true,
  createReader: () => {
    let at = 0
    return { readEntries: (ok) => { const got = inside.slice(at, at + batch); at += batch; setTimeout(() => ok(got), 0) } }
  },
})

test('fix 139: a dropped folder walked whole, a folder before what is in it, hidden ones left out', async () => {
  const dropped = [{ entry: folderEntry('project', [
    fileEntry('run.sh'), fileEntry('.env'), folderEntry('inputs', [fileEntry('b.dat'), fileEntry('a.dat'), fileEntry('c.dat')]),
    folderEntry('.git', [fileEntry('HEAD')]), fileEntry('notes.txt')]) }, { file: { name: 'loose.txt', size: 1 } }]
  const t = await walkEntries(dropped)
  assert.deepEqual(t.folders, ['project', 'project/inputs'])
  assert.deepEqual(t.files.map((f) => f.rel), ['project/inputs/a.dat', 'project/inputs/b.dat', 'project/inputs/c.dat',
    'project/notes.txt', 'project/run.sh', 'loose.txt'])
  assert.equal(t.hidden, 2)
  const few = await walkEntries(dropped, 3)
  assert.ok(few.more && few.files.length + few.folders.length === 3)
})

test('fix 139: a chosen folder, from each file\'s path in it', () => {
  const f = (p) => ({ name: p.split('/').pop(), size: 1, webkitRelativePath: p })
  const t = treeFromPicked([f('project/run.sh'), f('project/inputs/deep/x.csv'), f('project/.git/HEAD'), f('project/inputs/a.dat')])
  assert.deepEqual(t.folders, ['project', 'project/inputs', 'project/inputs/deep'])
  assert.deepEqual(t.files.map((x) => x.rel), ['project/run.sh', 'project/inputs/deep/x.csv', 'project/inputs/a.dat'])
  assert.equal(t.hidden, 1)
})

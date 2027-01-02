import { test } from 'node:test'
import assert from 'node:assert/strict'
import { destinationsFor, entrySize, preferValues, roomWords, withAdded } from './moves.js'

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
  // 1.97.3: what the NAS's compression would make of it
  assert.equal(roomWords(5.2e12, 4.1e12, fmt, 1.4).fits, 'maybe')
  assert.match(roomWords(5.2e12, 4.1e12, fmt, 1.4).words, /may fit, as your lab's data there takes 1.40 times less space/)
  assert.equal(roomWords(9e12, 4.1e12, fmt, 1.4).fits, false)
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

test('each folder its own NAS: rows, switching, and the saves in order', async () => {
  const { folderRows, startValue, changesFor, planSaves, withChanges, goingTo, coveredBy, destKey } = await import('./moves.js')
  const row = { server: 'fs1', path: '/scratch', folders: ['ann', 'cy'], folder_bytes: { ann: 500, cy: 300 } }
  const copies = [
    { site: 'hpc1', nas: 'nas1', on: 'fs1:/scratch', lead: 'pi1', chose: true, roots: [
      { root: '/scratch', folders: [{ id: '@ann', name: 'ann', chosen: true }, { id: '@cy', name: 'cy', chosen: false }] }] },
    { site: 'hpc1', nas: 'nas2', on: 'fs1:/scratch', lead: 'pi1', chose: false, roots: [
      { root: '/scratch', folders: [{ id: '@ann', name: 'ann', chosen: false }, { id: '@cy', name: 'cy', chosen: false }] }] },
  ]
  const dests = destinationsFor(row, copies, [{ server: 'nas1' }, { server: 'nas2' }])
  const rows = folderRows(dests)
  const [k1, k2] = dests.map(destKey)
  assert.deepEqual(rows.map((r) => [r.name, startValue(r), r.offers.map((o) => o.nas)]),
    [['ann', k1, ['nas1', 'nas2']], ['cy', '', ['nas1', 'nas2']]])
  assert.deepEqual(changesFor(rows, {}), {})                       // nothing moved, nothing to save
  // ann switches to nas2, cy goes to nas1
  const values = { ann: k2, cy: k1 }
  const ch = changesFor(rows, values)
  assert.deepEqual(ch[k2], { add: [{ id: '@ann', name: 'ann' }], drop: [] })
  assert.deepEqual(ch[k1], { add: [{ id: '@cy', name: 'cy' }], drop: [{ id: '@ann', name: 'ann' }] })
  const plan = planSaves(dests, ch)
  assert.deepEqual(plan.map((p) => p.copy.nas), ['nas1', 'nas2'])  // both add: by name
  assert.deepEqual(withChanges(copies[0], plan[0].roots)['/scratch'].folders, ['@cy'])
  assert.deepEqual(withChanges(copies[0], plan[0].roots, new Set(['ann']))['/scratch'].folders, ['@ann', '@cy'])  // nas2 didn't take ann: kept
  assert.deepEqual(withChanges(copies[1], plan[1].roots)['/scratch'].folders, ['@ann'])
  assert.deepEqual(goingTo(rows, values, (e) => row.folder_bytes[e.name]), { nas2: 500, nas1: 300 })
  // a drop alone comes after the adds
  const onlyDrop = planSaves(dests, { [k1]: { add: [], drop: [{ id: '@ann', name: 'ann' }] }, [k2]: { add: [{ id: '@ann', name: 'ann' }], drop: [] } })
  assert.deepEqual(onlyDrop.map((p) => p.copy.nas), ['nas2', 'nas1'])
  // a folder inside one that goes somewhere goes with it
  assert.deepEqual(coveredBy([{ name: 'ann', now: [k1] }, { name: 'ann/runs', now: [] }, { name: 'cy', now: [] }], {}), { 'ann/runs': k1 })
})

test('a folder on two NAS: as now, or one of them only', async () => {
  const { folderRows, startValue, changesFor, destKey } = await import('./moves.js')
  const row = { server: 'fs1', path: '/scratch', folders: ['ann'] }
  const copies = ['nas1', 'nas2'].map((nas) => ({ site: 'hpc1', nas, on: 'fs1:/scratch', lead: 'pi1', chose: false,
    roots: [{ root: '/scratch', folders: [{ id: '@ann', name: 'ann', chosen: true }] }] }))
  const dests = destinationsFor(row, copies, [])
  const [r] = folderRows(dests)
  const [k1, k2] = dests.map(destKey)
  assert.equal(startValue(r), 'keep')
  assert.deepEqual(changesFor([r], { ann: 'keep' }), {})
  assert.deepEqual(changesFor([r], { ann: k2 }), { [k1]: { add: [], drop: [{ id: '@ann', name: 'ann' }] } })
})

test('a copy named apart from its NAS lands on the NAS it names', async () => {
  const { folderRows, nasOf } = await import('./moves.js')
  const row = { server: 'fs1', path: '/scratch', folders: ['ann'] }
  const copies = [{ site: 'hpc1', nas: 'nas1-scratch', to: 'nas1', on: 'fs1:/scratch', lead: 'pi1',
    roots: [{ root: '/scratch', folders: [{ id: '@ann', name: 'ann', chosen: false }] }] }]
  const dests = destinationsFor(row, copies, [{ server: 'nas1' }])
  assert.equal(dests.length, 1)
  assert.equal(folderRows(dests)[0].offers[0].nas, 'nas1')
  assert.equal(nasOf(copies[0]), 'nas1')
  assert.equal(nasOf({ nas: 'nas2' }), 'nas2')                      // an older gate: the copy's own name
  assert.equal(destinationsFor(row, copies, [{ server: 'nas2' }]).length, 0)
})

test("Move to… from the plan: the suggested NAS set for each top folder going nowhere yet", () => {
  const rows = [
    { name: 'frames', now: [], offers: [{ key: 'a', nas: 'nas-02' }, { key: 'b', nas: 'nas-03' }] },
    { name: 'frames/x', now: [], offers: [{ key: 'b2', nas: 'nas-03' }] },
    { name: 'runs', now: ['a'], offers: [{ key: 'a', nas: 'nas-02' }, { key: 'b', nas: 'nas-03' }] },
    { name: 'logs', now: [], offers: [{ key: 'a', nas: 'nas-02' }] },
  ]
  assert.deepEqual(preferValues(rows, 'nas-03'), { frames: 'b' })
  assert.deepEqual(preferValues(rows, 'nas-02'), { frames: 'a', logs: 'a' })
  assert.deepEqual(preferValues(rows, null), {})
  // a copy set up deeper: every folder named under its root
  const deeper = [
    { name: 'ann/frames', now: [], offers: [{ key: 'c', nas: 'nas-03' }] },
    { name: 'ann/logs', now: [], offers: [{ key: 'c', nas: 'nas-03' }] },
  ]
  assert.deepEqual(preferValues(deeper, 'nas-03'), { 'ann/frames': 'c', 'ann/logs': 'c' })
})

test('how often (1.98.0): a folder copied once, set anew or as it was', async () => {
  const { folderRows, startMode, canOnce, changesFor, planSaves, withChanges, destKey } = await import('./moves.js')
  const row = { server: 'fs1', path: '/scratch', folders: ['ann', 'bo', 'cy'] }
  const copies = [{ site: 'hpc1', nas: 'nas1', on: 'fs1:/scratch', lead: 'pi1', chose: true, once: true, roots: [
    { root: '/scratch', folders: [
      { id: '@ann', name: 'ann', chosen: true, once: '2027-01-02T10:00:00', once_done: '2027-01-03T02:00:00' },
      { id: '@bo', name: 'bo', chosen: true },
      { id: '@cy', name: 'cy', chosen: false }] }] }]
  const dests = destinationsFor(row, copies, [])
  const rows = folderRows(dests)
  const [k] = dests.map(destKey)
  const by = Object.fromEntries(rows.map((r) => [r.name, r]))
  assert.deepEqual(rows.map((r) => startMode(r)), ['once', 'night', 'night'])
  assert.equal(by.ann.offers[0].onceDone, '2027-01-03T02:00:00')
  assert.equal(canOnce(by.cy, k), true)
  assert.equal(canOnce(by.cy, ''), false)
  assert.deepEqual(changesFor(rows, {}, {}), {})                        // as it is: nothing to save
  // cy goes once; bo from every night to once; ann back to every night
  const ch = changesFor(rows, { cy: k }, { cy: 'once', bo: 'once', ann: 'night' })
  assert.deepEqual(ch[k].add, [{ id: '@cy', name: 'cy' }])
  assert.deepEqual(ch[k].once.map((x) => x.id), ['@bo', '@cy'])
  assert.deepEqual(ch[k].night.map((x) => x.id), ['@ann'])
  const plan = planSaves(dests, ch)
  assert.equal(plan.length, 1)
  const picks = withChanges(copies[0], plan[0].roots)['/scratch']
  assert.deepEqual(picks.folders, ['@ann', '@bo', '@cy'])
  assert.deepEqual(picks.once, ['@bo', '@cy'])
  // only how often changed: still a save
  const alone = changesFor(rows, {}, { bo: 'once' })
  assert.equal(planSaves(dests, alone).length, 1)
  // a copy whose gate doesn't know once: every night, whatever is asked
  const old = [{ ...copies[0], once: false }]
  const oldRows = folderRows(destinationsFor(row, old, []))
  assert.equal(canOnce(oldRows[2], k), false)
  assert.deepEqual(changesFor(oldRows, { cy: k }, { cy: 'once' })[k], { add: [{ id: '@cy', name: 'cy' }], drop: [] })
})

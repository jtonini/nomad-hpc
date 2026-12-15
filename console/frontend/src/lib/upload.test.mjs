import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { Sha256, sha256Hex, textBytes } from './sha256.js'
import { joinPath, otherName, parentOf, sendFile, sizeWords, timeLeft, uploadId, NAME_OK } from './upload.js'

const node = (b) => createHash('sha256').update(b).digest('hex')

test('fix 135: the fingerprint is SHA-256, fed in any pieces', () => {
  assert.equal(sha256Hex(new Uint8Array(0)), node(Buffer.alloc(0)))
  assert.equal(sha256Hex(textBytes('abc')), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  for (const n of [1, 55, 56, 63, 64, 65, 119, 120, 1000, 100003]) {
    const b = randomBytes(n)
    const h = new Sha256()
    for (let at = 0; at < n;) { const k = 1 + ((at * 7919) % 97); h.update(b.subarray(at, at + k)); at += k }
    assert.equal(h.hex(), node(b), `length ${n}`)
    assert.equal(h.hex(), node(b), 'hex() leaves it as it was')
  }
  const a = new Sha256().update(textBytes('hello '))
  const b = a.clone().update(textBytes('world'))
  assert.equal(a.update(textBytes('there')).hex(), node('hello there'))
  assert.equal(b.hex(), node('hello world'))
})

test('fix 135: the id is the hub\'s (nomad.submit.files.upload_id)', () => {
  assert.equal(uploadId('kim', 'c1', '/home/kim/a.dat', 20, 1700000000000),
               node('kim|c1|/home/kim/a.dat|20|1700000000000').slice(0, 24))
})

test('fix 135: names, sizes, times', () => {
  assert.equal(joinPath('/home/kim/', 'a.dat'), '/home/kim/a.dat')
  assert.equal(parentOf('/home/kim/run'), '/home/kim')
  assert.equal(parentOf('/home'), '/')
  assert.equal(sizeWords(512), '512 bytes')
  assert.equal(sizeWords(1500), '1.5 KB')                          // fix 136: 1000s are KB, MB, GB
  assert.equal(sizeWords(2e9), '2.0 GB')
  assert.equal(sizeWords(2 * 1024 ** 3), '2.1 GB')
  assert.equal(sizeWords(2 * 1024 ** 3, true), '2.0 GiB')           // and 1024s are KiB, MiB, GiB
  assert.equal(sizeWords(1536, true), '1.5 KiB')
  assert.equal(timeLeft(60 * 1000 * 1000 * 3, 1000), 'about 3 minutes left')
  assert.equal(timeLeft(10, 1000), 'less than a minute left')
  assert.equal(otherName('kim.dat', new Set(['kim (2).dat'])), 'kim (3).dat')
  assert.equal(otherName('README', new Set()), 'README (2)')
  assert.ok(NAME_OK('run 1.csv') && !NAME_OK('.bashrc') && !NAME_OK('a/b') && !NAME_OK(''))
})

// The Console and the cluster, in memory: put-status and put as the gate does them.
function cluster({ there = {}, busyOnce = false, blinkOnce = false, confirmFirst = false } = {}) {
  const parts = {}
  const files = { ...there }
  const sent = []
  let busy = busyOnce
  let blink = blinkOnce
  let confirm = confirmFirst
  const json = (status, d) => ({ ok: status < 400, status, json: async () => d })
  const fetchImpl = async (url, init = {}) => {
    const u = new URL(url, 'http://x')
    const p = Object.fromEntries(u.searchParams)
    if (u.pathname === '/api/files/put-status') {
      return json(200, { ok: true, have: (parts[p.upload] || Buffer.alloc(0)).length, exists: p.path in files,
                         there: p.path in files ? 'file' : null, free: 1e12 })
    }
    if (blink) { blink = false; throw new TypeError('Failed to fetch') }
    if (confirm) { confirm = false; return json(428, { detail: { confirm: 'password', message: 'Confirm it\'s you' } }) }
    if (busy) { busy = false; return json(200, { ok: false, busy: true, error: 'busy' }) }
    const off = Number(p.offset)
    const total = Number(p.total)
    const piece = Buffer.from(init.body)
    sent.push([off, piece.length])
    if (off === 0 && p.path in files && !p.replace) return json(200, { ok: false, exists: true, error: 'there already' })
    const have = Buffer.concat([(parts[p.upload] || Buffer.alloc(0)).subarray(0, off), piece])
    if ((parts[p.upload] || Buffer.alloc(0)).length < off) {
      return json(200, { ok: false, have: parts[p.upload].length, error: 'only part' })
    }
    parts[p.upload] = have
    if (have.length < total) return json(200, { ok: true, have: have.length, done: false })
    if (node(have) !== p.sha256) { delete parts[p.upload]; return json(200, { ok: false, have: 0, error: 'not whole' }) }
    files[p.path] = have
    delete parts[p.upload]
    return json(200, { ok: true, done: true, size: total, sha256: node(have), reads: 'group' })
  }
  return { fetchImpl, files, parts, sent }
}

const fileOf = (b, modified = 1700000000000) => new File([b], 'a.dat', { lastModified: modified })
const base = { site: 'c1', path: '/home/kim/a.dat', user: 'kim', piece: 1000, wait: async () => {} }

test('fix 135: a file goes in pieces and arrives whole', async () => {
  const blob = randomBytes(3500)
  const c = cluster()
  const seen = []
  const got = await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl, onProgress: (p) => seen.push(p.done) })
  assert.ok(got.ok && got.done && got.sha256 === node(blob))
  assert.deepEqual(c.sent, [[0, 1000], [1000, 1000], [2000, 1000], [3000, 500]])
  assert.deepEqual(seen, [1000, 2000, 3000, 3500])
  assert.ok(Buffer.from(c.files['/home/kim/a.dat']).equals(blob))
  const empty = await sendFile({ ...base, path: '/home/kim/e.dat', file: fileOf(new Uint8Array(0)), fetchImpl: c.fetchImpl })
  assert.ok(empty.done)
})

test('fix 135: after a break it goes on from what is there', async () => {
  const blob = randomBytes(3500)
  const c = cluster()
  const id = uploadId('kim', 'c1', '/home/kim/a.dat', 3500, 1700000000000)
  c.parts[id] = blob.subarray(0, 2000)                              // sent before the laptop closed
  const got = await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl })
  assert.ok(got.done)
  assert.deepEqual(c.sent, [[2000, 1000], [3000, 500]])
})

test('fix 135: blinks, a busy cluster, saying it is you', async () => {
  const blob = randomBytes(1500)
  const c = cluster({ busyOnce: true, blinkOnce: true, confirmFirst: true })
  const first = await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl })
  assert.ok(!first.ok && first.confirm === 'password')
  const got = await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl })
  assert.ok(got.done)
})

test('fix 135: never over a file unless asked; a changed piece goes again', async () => {
  const blob = randomBytes(1500)
  const c = cluster({ there: { '/home/kim/a.dat': Buffer.from('old') } })
  const got = await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl })
  assert.ok(!got.ok && got.exists && c.sent.length === 0)          // asked before anything is sent
  assert.ok((await sendFile({ ...base, file: fileOf(blob), fetchImpl: c.fetchImpl, replace: true })).done)
  const ac = new AbortController()
  ac.abort()
  assert.ok((await sendFile({ ...base, path: '/home/kim/b.dat', file: fileOf(blob), fetchImpl: c.fetchImpl, signal: ac.signal })).cancelled)
})

test('fix 135: times and the path above a folder', async () => {
  const { crumbs, stamp } = await import('./upload.js')
  const now = new Date(2026, 10, 18, 9, 0)
  assert.equal(stamp(new Date(2026, 10, 17, 14, 5).getTime() / 1000, now), '17 Nov 14:05')
  assert.equal(stamp(new Date(2025, 0, 2, 8, 0).getTime() / 1000, now), '2 Jan 2025')
  assert.equal(stamp(0, now), '')
  assert.deepEqual(crumbs('/home/kim/run').map((c) => c.path), ['/', '/home', '/home/kim', '/home/kim/run'])
  assert.deepEqual(crumbs('/').map((c) => c.name), ['/'])
})

test('fix 135: the rsync command with the file\'s own name', async () => {
  const { withName } = await import('./upload.js')
  const cmd = 'rsync -av --partial --progress FILE kim@c1.example.edu:/home/kim/run/'
  assert.equal(withName(cmd, 'big.tar'), 'rsync -av --partial --progress big.tar kim@c1.example.edu:/home/kim/run/')
  assert.equal(withName(cmd, "kim's data.csv"), "rsync -av --partial --progress 'kim'\\''s data.csv' kim@c1.example.edu:/home/kim/run/")
  assert.equal(withName(cmd, '-x'), "rsync -av --partial --progress './-x' kim@c1.example.edu:/home/kim/run/")
})

test('fix 136: one ruler, said honestly; a limit said roughly', async () => {
  const { aboutSize, otherRuler, binaryNow, chooseBinary, setSiteUnits, resetUnits } = await import('./units.js')
  const store = {}
  globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v) }, removeItem: (k) => { delete store[k] } }
  resetUnits()
  assert.equal(binaryNow(), false)                                  // TB unless the site says otherwise
  setSiteUnits('binary')
  assert.equal(binaryNow(), true)
  chooseBinary(false)                                                // a person's choice wins, on every page
  assert.equal(binaryNow(), false)
  resetUnits()
  assert.equal(aboutSize(2048 * 1024 * 1024, false), 'about 2 GB')
  assert.equal(aboutSize(2048 * 1024 * 1024, true), '2.0 GiB')
  assert.equal(aboutSize(3.5e9, false), '3.5 GB')
  const r = otherRuler(4.5 * 1024 ** 4, true)
  assert.equal(r.shown, '4.5 TiB')
  assert.equal(r.other, '4.9 TB')
  assert.match(r.why, /du -h/)
  assert.equal(otherRuler(500, false), null)
})

test('a typed path: from /, from ~ (home there) or from the folder one is in, made the full path the gate takes', async () => {
  const { typedPath } = await import('./upload.js')
  const here = '/home/kim/run'
  const home = '/home/kim'
  assert.equal(typedPath('/scratch', here, home), '/scratch')
  assert.equal(typedPath('  /scratch/kim/  ', here, home), '/scratch/kim')
  assert.equal(typedPath('/scratch//kim///data', here, home), '/scratch/kim/data')
  assert.equal(typedPath('~', here, home), '/home/kim')
  assert.equal(typedPath('~/data/./in', here, home), '/home/kim/data/in')
  assert.equal(typedPath('out', here, home), '/home/kim/run/out')
  assert.equal(typedPath('../other', here, home), '/home/kim/other')
  assert.equal(typedPath('/../../etc/..', here, home), '/')
  assert.equal(typedPath('/', here, home), '/')
  assert.equal(typedPath('', here, home), null)
  assert.equal(typedPath('   ', here, home), null)
  assert.equal(typedPath('~kim', here, home), '/home/kim/run/~kim')
})

test('Tab in a typed path: the folder to read and the start of a name, as typed', async () => {
  const { completeParts } = await import('./upload.js')
  const here = '/home/kim/run'
  const home = '/home/kim'
  assert.deepEqual(completeParts('/scr', here, home), { dir: '/', part: 'scr', prefix: '/' })
  assert.deepEqual(completeParts('/scratch/', here, home), { dir: '/scratch', part: '', prefix: '/scratch/' })
  assert.deepEqual(completeParts('/scratch/ki', here, home), { dir: '/scratch', part: 'ki', prefix: '/scratch/' })
  assert.deepEqual(completeParts('~/da', here, home), { dir: '/home/kim', part: 'da', prefix: '~/' })
  assert.deepEqual(completeParts('~', here, home), { dir: '/home/kim', part: '', prefix: '~/' })
  assert.deepEqual(completeParts('ou', here, home), { dir: '/home/kim/run', part: 'ou', prefix: '' })
  assert.deepEqual(completeParts('../ot', here, home), { dir: '/home/kim', part: 'ot', prefix: '../' })
  assert.equal(completeParts('/scratch/..', here, home), null)
})

test('Tab: the folders that start so, and the start they share', async () => {
  const { completeWith } = await import('./upload.js')
  const names = ['data', 'data-old', 'dates', 'runs', '.cache']
  assert.deepEqual(completeWith(names, 'ru'), { matches: ['runs'], common: 'runs' })
  assert.deepEqual(completeWith(names, 'dat'), { matches: ['data', 'data-old', 'dates'], common: 'dat' })
  assert.deepEqual(completeWith(names, 'data'), { matches: ['data', 'data-old'], common: 'data' })
  assert.deepEqual(completeWith(names, 'x'), { matches: [], common: '' })
  assert.deepEqual(completeWith(names, ''), { matches: ['data', 'data-old', 'dates', 'runs'], common: '' })
  assert.deepEqual(completeWith(names, '.c'), { matches: ['.cache'], common: '.cache' })
})

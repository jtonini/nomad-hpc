// Fix 78: unsaved script changes, per person and script; return paths on this site only.
//   node --test src/lib/drafts.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'

const local = new Map()
const session = new Map()
const storage = (m) => ({
  getItem: (k) => (m.has(k) ? m.get(k) : null),
  setItem: (k, v) => m.set(k, String(v)),
  removeItem: (k) => m.delete(k),
  key: (i) => [...m.keys()][i] ?? null,
  get length() { return m.size },
})
globalThis.localStorage = storage(local)
globalThis.sessionStorage = storage(session)
globalThis.window = { location: { origin: 'https://console.example.edu' } }

const D = await import('./drafts.js')
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url')
const as = (sub) => local.set('nomad_token', `${b64({ alg: 'HS256' })}.${b64({ sub, sid: 's' })}.x`)

beforeEach(() => { local.clear(); session.clear() })

test('one draft per person and script: another script never drops one, another person never sees it', () => {
  as('amy')
  D.keepDraft({ site: 'hpc1', path: '/s/a.sh', sha: 'x', text: 'A' })
  D.keepDraft({ site: 'hpc1', path: '/s/b.sh', sha: 'y', text: 'B' })
  D.dropDraft('hpc1', '/s/b.sh')
  assert.equal(D.readDraft('hpc1', '/s/a.sh').text, 'A')
  assert.equal(D.readDraft('hpc1', '/s/b.sh'), null)
  assert.equal(D.readDraft('hpc0', '/s/a.sh'), null)
  as('bob')
  assert.equal(D.readDraft('hpc1', '/s/a.sh'), null)
  local.delete('nomad_token')
  assert.equal(D.readDraft('hpc1', '/s/a.sh'), null)
  as('amy')
  assert.equal(D.readDraft('hpc1', '/s/a.sh').text, 'A')
  D.dropAllDrafts()
  assert.equal(D.readDraft('hpc1', '/s/a.sh'), null)
})

test('the newest ten are kept', async () => {
  as('amy')
  for (let i = 0; i < 12; i++) {
    D.keepDraft({ site: 'hpc1', path: `/s/${i}.sh`, sha: 'x', text: String(i) })
    await new Promise((r) => setTimeout(r, 2))
  }
  assert.equal(session.size, 10)
  assert.equal(D.readDraft('hpc1', '/s/0.sh'), null)
  assert.equal(D.readDraft('hpc1', '/s/11.sh').text, '11')
})

test("a return address is a path on this site, as the browser reads it", async () => {
  // session.js imports sessionKeeper and drafts only
  const { sitePath } = await import('./session.js')
  assert.equal(sitePath('/submit?site=hpc1&script=%2Fs%2Fa.sh'), '/submit?site=hpc1&script=%2Fs%2Fa.sh')
  for (const bad of ['//evil.example/x', '/\t/evil.example/x', '/\n/evil.example/x', '/\\evil.example', 'https://evil.example/',
    'javascript:alert(1)', '', null]) {
    assert.equal(sitePath(bad), null, JSON.stringify(bad))
  }
})

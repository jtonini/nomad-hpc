// Fix 77: a session renewed only while in use, warned about before it ends.
//   node --test src/lib/sessionKeeper.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'

const store = new Map()
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}
const session = new Map()
globalThis.sessionStorage = {
  getItem: (k) => (session.has(k) ? session.get(k) : null),
  setItem: (k, v) => session.set(k, String(v)),
  removeItem: (k) => session.delete(k),
}

const K = await import('./sessionKeeper.js')

const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url')
const token = (claims) => `${b64({ alg: 'HS256' })}.${b64(claims)}.sig`
const T0 = 1_800_000_000_000
const s = (ms) => Math.floor(ms / 1000)

beforeEach(() => { store.clear(); session.clear() })

test('a token says who and which session; renewing it keeps both', () => {
  const a = token({ sub: 'amy', sid: 'x1', iat: 1, exp: 2 })
  const b = token({ sub: 'amy', sid: 'x1', iat: 5, exp: 9 })
  assert.equal(K.claimsOf(a).sub, 'amy')
  assert.equal(K.sessionOf(a), K.sessionOf(b))
  assert.notEqual(K.sessionOf(a), K.sessionOf(token({ sub: 'amy', sid: 'x2' })))
  assert.equal(K.claimsOf('nonsense'), null)
  assert.equal(K.sessionOf(null), '')
})

test('renewed only after use since its token was given, and only every two minutes', async () => {
  const asked = []
  const fetcher = async (url, opts) => {
    asked.push([url, opts.headers.Authorization])
    return { ok: true, json: async () => ({ token: token({ sub: 'amy', sid: 'x', iat: s(T0 + 300000), exp: s(T0 + 300000) + 1800 }),
                                              session: { idle_minutes: 30, ends: s(T0) + 43200 } }) }
  }
  const first = token({ sub: 'amy', sid: 'x', iat: s(T0), exp: s(T0) + 1800 })
  localStorage.setItem(K.TOKEN, first)
  // no use since it was given: nothing asked, not yet a warning
  assert.equal(await K.keepGoing({ now: T0 + 300000, fetcher }), 'ok')
  assert.equal(asked.length, 0)
  // used a minute after: renewed (headers: a read, the page's own session request)
  K.noteActivity(T0 + 60000, true)
  assert.equal(await K.keepGoing({ now: T0 + 300000, fetcher }), 'renewed')
  assert.deepEqual(asked[0], ['/api/auth/refresh', `Bearer ${first}`])
  assert.notEqual(localStorage.getItem(K.TOKEN), first)
  assert.equal(K.idleMinutes(), 30)
  // the new token, used before it was given: left alone until it nears its end, then a warning
  assert.equal(await K.keepGoing({ now: T0 + 400000, fetcher }), 'ok')
  assert.equal(await K.keepGoing({ now: T0 + 300000 + 1800000 - 60000, fetcher }), 'warn')
  assert.equal(await K.keepGoing({ now: T0 + 300000 + 1800000 + 1, fetcher }), 'expired')
  assert.equal(asked.length, 1)
})

test("an administrator's own session waiting behind View as is kept going with it", async () => {
  const fetcher = async (url, opts) => ({ ok: true, json: async () => ({ token: `new:${opts.headers.Authorization}` }) })
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'a', jti: 'v', iat: s(T0), exp: s(T0) + 1800 }))
  localStorage.setItem('nomad_token_own', token({ sub: 'root', sid: 'a', iat: s(T0), exp: s(T0) + 1800 }))
  K.noteActivity(T0 + 200000, true)
  assert.equal(await K.keepGoing({ now: T0 + 300000, fetcher }), 'renewed')
  assert.match(localStorage.getItem('nomad_token_own'), /^new:Bearer /)
})

test('a renewal refused near the end warns; the sign-in page says why, once', async () => {
  const fetcher = async () => ({ ok: false, json: async () => ({}) })
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'x', iat: s(T0), exp: s(T0) + 1800 }))
  K.noteActivity(T0 + 1000, true)
  assert.equal(await K.keepGoing({ now: T0 + 1800000 - 30000, fetcher }), 'warn')
  localStorage.setItem('nomad_idle_minutes', '45')
  assert.match(K.endedWhy(T0 + 1800001), /after 45 minutes without use/)
  assert.match(K.endedWhy(T0 + 60000), /ended: signed out on another page/)
  localStorage.setItem('nomad_session_ends', String(s(T0) + 1800))
  assert.match(K.endedWhy(T0 + 1800001), /reached its limit/)
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', iat: 1, exp: 2 }))           // from before fix 77
  assert.match(K.endedWhy(T0), /Console was updated/)
  K.rememberWhy('why')
  assert.equal(K.takeWhy(), 'why')
  assert.equal(K.takeWhy(), null)
})

test('signed out: nothing to keep going', async () => {
  assert.equal(await K.keepGoing({ now: T0 }), 'none')
})

test("the server's clock, not this browser's", async () => {
  // this browser runs 40 minutes fast: a fresh token is not taken for expired
  const skew = 40 * 60 * 1000
  K.noteSession({ idle_minutes: 30, ends: s(T0) + 43200, now: s(T0) }, T0 + skew)
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'x', iat: s(T0), exp: s(T0) + 1800 }))
  assert.equal(await K.keepGoing({ now: T0 + skew + 60000, fetcher: async () => ({ ok: false, status: 500 }) }), 'ok')
  assert.equal(K.expiresAt(), T0 + 1800000 + skew)
  // and use before the token was given (by the server's clock) isn't use after it
  K.noteActivity(T0 + skew - 30000, true)
  let asked = 0
  assert.equal(await K.keepGoing({ now: T0 + skew + 300000, fetcher: async () => { asked++; return { ok: false } } }), 'ok')
  assert.equal(asked, 0)
})

test('the end nothing renews is said as such, and a refused renewal signs out', async () => {
  K.noteSession({ idle_minutes: 30, ends: s(T0) + 600, now: s(T0) }, T0)
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'x', iat: s(T0), exp: s(T0) + 600 }))
  K.noteActivity(T0 + 400000, true)
  let asked = 0
  const fetcher = async () => { asked++; return { ok: true, status: 200, json: async () => ({}) } }
  assert.equal(await K.keepGoing({ now: T0 + 500000, fetcher }), 'ending')     // within 2 minutes of its end
  assert.equal(asked, 0)                                                        // nothing to renew
  // a View as's own end, from its token
  localStorage.setItem('nomad_session_ends', String(s(T0) + 43200))
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'x', jti: 'v', iat: s(T0), exp: s(T0) + 1800, until: s(T0) + 1000 }))
  assert.equal(await K.keepGoing({ now: T0 + 900000, fetcher }), 'ending')
  assert.equal(K.hardEnd(), T0 + 1000000)
  // signed out elsewhere: the renewal is refused, and that is the end of it here
  localStorage.setItem(K.TOKEN, token({ sub: 'amy', sid: 'x', iat: s(T0), exp: s(T0) + 1800 }))
  K.noteActivity(T0 + 200000, true)
  assert.equal(await K.keepGoing({ now: T0 + 300000, fetcher: async () => ({ ok: false, status: 401 }) }), 'ended')
})

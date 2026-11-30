// Sessions (fix 77). A token lasts the Console's idle time (30 minutes
// unless set otherwise). The page asks for a new one only while the person
// is using it -- a key, a click, the mouse, in any of its tabs -- so a page
// left alone is signed out by itself, and its contents go with it. Two
// minutes before, it says so and offers to stay signed in. No session goes
// past its end (12 hours after signing in), nor a View as past its own: two
// minutes before that, it says so (staying signed in can't help then).
// Times are the server's: the browser's clock is put right by the offset the
// server's answers give (its own "now").

export const TOKEN = 'nomad_token'
const OWN_TOKEN = 'nomad_token_own'
const ACTIVE = 'nomad_active_at'
const IDLE = 'nomad_idle_minutes'
const ENDS = 'nomad_session_ends'
const OFFSET = 'nomad_clock_offset'
// Why the sign-in page is shown (this tab only, read once).
export const SIGNED_OUT = 'nomad_signed_out'
export const WARN_MS = 2 * 60 * 1000
// A token is renewed at most this often, and only after use since it was given.
export const RENEW_AFTER_MS = 2 * 60 * 1000

function read(key) {
  try { return localStorage.getItem(key) } catch { return null }
}

function write(key, value) {
  try { localStorage.setItem(key, value) } catch { /* no storage: the session simply ends */ }
}

// A token's claims (not checked here: the server checks every request).
export function claimsOf(token) {
  if (typeof token !== 'string') return null
  const part = token.split('.')[1]
  if (!part) return null
  try {
    const b64 = part.replace(/-/g, '+').replace(/_/g, '/')
    return JSON.parse(atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4)))
  } catch {
    return null
  }
}

// Who and which session a token is (renewing it keeps both).
export function sessionOf(token) {
  const c = claimsOf(token)
  return c ? `${c.sub || ''}\u0000${c.sid || ''}\u0000${c.jti || ''}` : ''
}

// The server's clock less this browser's (ms), from its last "now".
export function offset() {
  const n = Number(read(OFFSET))
  return Number.isFinite(n) ? n : 0
}

// A time of the server's (seconds) as this browser's clock (ms).
const local = (serverSeconds) => serverSeconds * 1000 - offset()

export function noteSession(info, now = Date.now()) {
  if (!info) return
  if (Number(info.idle_minutes) >= 5) write(IDLE, String(info.idle_minutes))
  if (Number(info.ends) > 0) write(ENDS, String(info.ends))
  if (Number(info.now) > 0) write(OFFSET, String(Math.round(info.now * 1000 - now)))
}

export function idleMinutes() {
  const n = Number(read(IDLE))
  return n >= 5 ? n : 30
}

let written = 0
// The person did something: noted for every tab (at most every 15 s).
export function noteActivity(now = Date.now(), force = false) {
  if (!force && now - written < 15000) return
  written = now
  write(ACTIVE, String(now))
}

export function activeAt() {
  const n = Number(read(ACTIVE))
  return Number.isFinite(n) ? n : 0
}

// When the session in use ends whatever happens (ms, this browser's clock):
// 12 hours after signing in, or a View as's own end, whichever is first.
export function hardEnd(token = read(TOKEN)) {
  const c = claimsOf(token)
  const ends = Number(read(ENDS))
  const all = [ends > 0 ? local(ends) : Infinity, Number(c?.until) > 0 ? local(c.until) : Infinity]
  return Math.min(...all)
}

// What the sign-in page says, for why the session ended.
export function endedWhy(now = Date.now()) {
  const c = claimsOf(read(TOKEN))
  if (c && !c.sid) return 'The Console was updated: please sign in again.'
  if (now >= hardEnd() - 60000) {
    return 'Your session reached its limit. Sign in again to go on.'
  }
  if (c?.exp && local(c.exp) > now + 5000) {
    return 'Your session was ended: signed out on another page or computer.'
  }
  return `You were signed out after ${idleMinutes()} minutes without use.`
}

export function rememberWhy(text) {
  try { sessionStorage.setItem(SIGNED_OUT, text) } catch { /* shown or not */ }
}

export function takeWhy() {
  try {
    const text = sessionStorage.getItem(SIGNED_OUT)
    sessionStorage.removeItem(SIGNED_OUT)
    return text
  } catch {
    return null
  }
}

// A new token for this session: { token } or { ended: true } when the server
// refuses it (signed out elsewhere, ended), or {} when it couldn't be asked.
async function renew(token, fetcher, now) {
  // X-Nomad-Reads: nothing changes here (answers kept); X-Nomad-Session: a
  // refused renewal is not the global 401 handling's (decided here).
  let res
  try {
    res = await fetcher('/api/auth/refresh', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'X-Nomad-Reads': '1', 'X-Nomad-Session': '1' },
    })
  } catch {
    return {}
  }
  if (res.status === 401) return { ended: true }
  if (!res.ok) return {}
  const data = await res.json().catch(() => ({}))
  noteSession(data.session, now)
  return typeof data.token === 'string' ? { token: data.token } : {}
}

// One look at the session: 'none' (signed out), 'expired', 'ended' (the
// server refused to go on with it), 'renewed', 'ending' (its hard end is
// within WARN_MS: nothing renews it), 'warn' (no use since its token was
// given, and it runs out within WARN_MS) or 'ok'.
export async function keepGoing({ now = Date.now(), fetcher = (u, o) => fetch(u, o) } = {}) {
  const token = read(TOKEN)
  if (!token) return 'none'
  const c = claimsOf(token)
  if (!c || !c.exp) return 'none'
  const exp = local(c.exp)
  if (now >= exp) return 'expired'
  const end = hardEnd(token)
  if (end - now <= WARN_MS) return 'ending'
  const given = local(c.iat || 0)
  // Used since the token was given (signing in itself isn't use after it).
  if (activeAt() > given + 5000 && now - given >= RENEW_AFTER_MS) {
    const got = await renew(token, fetcher, now)
    if (got.ended) return 'ended'
    if (got.token && read(TOKEN) === token) write(TOKEN, got.token)
    // An administrator's own session waits behind View as (or a PI view):
    // kept going with it, so Back to my view finds it.
    const own = read(OWN_TOKEN)
    const oc = claimsOf(own)
    if (own && oc && now < local(oc.exp) && now - local(oc.iat || 0) >= RENEW_AFTER_MS) {
      const o = await renew(own, fetcher, now)
      if (o.token && read(OWN_TOKEN) === own) write(OWN_TOKEN, o.token)
    }
    if (got.token) return 'renewed'
  }
  return exp - now <= WARN_MS ? 'warn' : 'ok'
}

// When the token in use runs out (ms, this browser's clock), or 0.
export function expiresAt() {
  const c = claimsOf(read(TOKEN))
  return c?.exp ? local(c.exp) : 0
}

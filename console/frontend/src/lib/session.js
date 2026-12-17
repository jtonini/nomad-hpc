import { here } from './base.js'
import { noteActivity, noteSession } from './sessionKeeper.js'
import { dropAllDrafts } from './drafts.js'

// A path on this site, or null: what a return address may be (fix 78). Parsed
// as the browser would (it drops tabs and newlines, so "/\t/host" is another
// site's), not by its first characters.
export function sitePath(want) {
  if (typeof want !== 'string' || !want.startsWith('/')) return null
  try {
    const u = new URL(want, window.location.origin)
    return u.origin === window.location.origin ? `${u.pathname}${u.search}${u.hash}` : null
  } catch {
    return null
  }
}

// Who is signed in, as the server last confirmed it (App checks /api/auth/me
// at startup and stores the answer here). The role only decides what is SHOWN:
// the server authorises every request itself, because anyone can type a URL.

export function currentUser() {
  try {
    return JSON.parse(localStorage.getItem('nomad_user') || 'null')
  } catch {
    return null
  }
}

export function roleOf(user = currentUser()) {
  return user?.role || 'viewer'
}

export function isAdmin(user) {
  return roleOf(user) === 'admin'
}

// Operators and admins see the whole installation; viewers see their own work.
export function isStaff(user) {
  return ['admin', 'operator'].includes(roleOf(user))
}

// View as (fix 57): an administrator sees the Console as one person does, read
// only, for half an hour. Their own session waits under OWN_* meanwhile and
// comes back on "Back to my view", when the View as session expires, or on
// signing out.
const OWN_TOKEN = 'nomad_token_own'
const OWN_USER = 'nomad_user_own'
// Where the administrator started View as (fix 60: Labs, say), to go back to.
const OWN_PAGE = 'nomad_page_own'

// A page of this Console: a path, never another site.
const inApp = (p) => {
  if (typeof p !== 'string' || !p.startsWith('/') || /[\\\s]/.test(p)) return false
  try { return new URL(p, window.location.origin).origin === window.location.origin } catch { return false }
}

export function viewingAs(user = currentUser()) {
  return user?.view_as_by ? user : null
}

// An administrator or operator who leads a lab, in the view they would have
// as its PI (fix 67): their own session as a viewer, the staff one waiting.
export function inPiView(user = currentUser()) {
  return user?.pi_view && !user?.view_as_by ? user : null
}

// Staff seeing the Console as a lower role sees it (fix 119): their own
// session as an operator or a viewer, the full one waiting. Not read only.
export function inRoleView(user = currentUser()) {
  return user?.role_view && !user?.view_as_by ? user : null
}

// The roles below this person's own, to see the Console as (fix 119).
export function rolesBelow(user = currentUser()) {
  const role = roleOf(user)
  return role === 'admin' ? ['operator', 'viewer'] : role === 'operator' ? ['viewer'] : []
}

// Keep the staff session (and the page) to come back to, once.
function keepOwn() {
  if (!localStorage.getItem(OWN_TOKEN)) {
    localStorage.setItem(OWN_TOKEN, localStorage.getItem('nomad_token') || '')
    localStorage.setItem(OWN_USER, localStorage.getItem('nomad_user') || 'null')
    localStorage.setItem(OWN_PAGE, window.location.pathname + window.location.search)
  }
}

async function post(path, body) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  let data = null
  try { data = await res.json() } catch { /* not the Console's answer */ }
  if (!res.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

// Switch to the PI view of the labs you lead (fix 67); Back to my view ends it.
export async function startPiView(to = '/lab?tab=members') {
  const data = await post('/api/auth/pi-view')
  keepOwn()
  localStorage.setItem('nomad_token', data.token)
  localStorage.setItem('nomad_user', JSON.stringify({ ...data.user, view_as_until: data.until * 1000 }))
  window.location.assign(here(inApp(to) ? to : '/home'))
}

// See the Console as a lower role sees it (fix 119); Back to my full view
// ends it. Opens Home, where that role starts.
export async function startRoleView(role, to = '/home') {
  const data = await post('/api/auth/role-view', { role })
  keepOwn()
  localStorage.setItem('nomad_token', data.token)
  localStorage.setItem('nomad_user', JSON.stringify({ ...data.user, view_as_until: data.until * 1000 }))
  window.location.assign(here(inApp(to) ? to : '/home'))
}

// What a control that would change something says while viewing as someone.
export const READ_ONLY = 'Read only: viewing as someone changes nothing.'

// to: where the view opens (a PI's lab, say); Home by default. asPi: as the
// PI of the labs they lead, whatever higher role they have (fix 67).
export async function startViewAs(username, to = '/home', { asPi = false } = {}) {
  const data = await post('/api/auth/view-as', asPi ? { username, as_pi: true } : { username })
  keepOwn()
  localStorage.setItem('nomad_token', data.token)
  const until = data.until ? data.until * 1000 : Date.now() + data.expires_minutes * 60000
  localStorage.setItem('nomad_user', JSON.stringify({ ...data.user, view_as_until: until }))
  window.location.assign(here(inApp(to) ? to : '/home'))
}

// A new sign-in (a password, campus sign-in, the demo's): nobody's session
// waits behind it, so an earlier administrator's never comes back.
export function saveSession(data) {
  localStorage.setItem('nomad_token', data.token)
  localStorage.setItem('nomad_user', JSON.stringify(data.user))
  noteSession(data.session)                // how long it waits unused, and when it ends (fix 77)
  noteActivity(Date.now(), true)
  if (data.signout_url) localStorage.setItem('nomad_signout', data.signout_url)
  else localStorage.removeItem('nomad_signout')
  localStorage.removeItem(OWN_TOKEN)
  localStorage.removeItem(OWN_USER)
  localStorage.removeItem(OWN_PAGE)
}

// Back to the administrator's own session, if one is waiting. true when it was.
export function restoreOwnSession() {
  const own = localStorage.getItem(OWN_TOKEN)
  if (!own) return false
  localStorage.setItem('nomad_token', own)
  localStorage.setItem('nomad_user', localStorage.getItem(OWN_USER) || 'null')
  localStorage.removeItem(OWN_TOKEN)
  localStorage.removeItem(OWN_USER)
  return true
}

// Ends the View as session for good (the server refuses its token from now
// on) and goes back to the administrator's own, on the page where they
// started it (Settings, where People is, if that isn't known).
export async function stopViewAs() {
  try { await fetch('/api/auth/view-as/stop', { method: 'POST' }) } catch { /* it ends at its time anyway */ }
  backToOwnView()
}

// Back to the administrator's own session without asking the server: the
// View as session ran out, or ended in another tab. false when there is none.
export function backToOwnView() {
  const from = localStorage.getItem(OWN_PAGE)
  if (!restoreOwnSession()) return false
  localStorage.removeItem(OWN_PAGE)
  window.location.assign(here(inApp(from) ? from : '/settings'))
  return true
}

// After campus sign-in, Sign out can also end the web server's session (the
// server's SSO_LOGOUT_URL, a path on this site); otherwise the next "Sign in
// with your university account" goes straight through. The server ends the
// session too (fix 77): its token answers nothing after this, wherever it
// was copied; { everywhere: true } ends every session of this person.
export async function signOut(options) {
  const everywhere = Boolean(options && options.everywhere === true)
  try {
    await fetch('/api/auth/logout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Nomad-Session': '1' },
      body: JSON.stringify({ everywhere }),
    })
  } catch { /* the server can't be reached: the token still runs out by itself */ }
  const after = localStorage.getItem('nomad_signout') || ''
  localStorage.removeItem('nomad_token')
  localStorage.removeItem('nomad_user')
  localStorage.removeItem('nomad_signout')
  localStorage.removeItem(OWN_TOKEN)
  localStorage.removeItem(OWN_USER)
  localStorage.removeItem(OWN_PAGE)
  dropAllDrafts()                       // unsaved script changes go with a sign-out (fix 78)
  const back = sitePath(after)
  if (back) {
    window.location.assign(here(back))
  } else {
    window.location.reload()
  }
}

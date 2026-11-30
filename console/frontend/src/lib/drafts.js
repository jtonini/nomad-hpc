// Unsaved changes to a job script (fix 78), kept in this tab only
// (sessionStorage): one per person and script, so opening another script
// never drops one, and someone else signing in here never sees another's.
// Sign out drops them all; being signed out for being away does not (the
// same person signing in again finds them).
import { claimsOf } from './sessionKeeper.js'

const PREFIX = 'nomad_edit_draft:'
const MOST = 10

function who() {
  try {
    return claimsOf(localStorage.getItem('nomad_token'))?.sub || ''
  } catch {
    return ''
  }
}

const keyOf = (user, site, path) => `${PREFIX}${JSON.stringify([user, site, path])}`

function keys() {
  const out = []
  try {
    for (let i = 0; i < sessionStorage.length; i++) {
      const k = sessionStorage.key(i)
      if (k && k.startsWith(PREFIX)) out.push(k)
    }
  } catch { /* none */ }
  return out
}

export function readDraft(site, path) {
  const user = who()
  if (!user) return null
  try {
    const d = JSON.parse(sessionStorage.getItem(keyOf(user, site, path)) || 'null')
    return d && d.user === user && d.site === site && d.path === path && typeof d.text === 'string' ? d : null
  } catch {
    return null
  }
}

export function keepDraft(d) {
  const user = who()
  if (!user) return
  try {
    sessionStorage.setItem(keyOf(user, d.site, d.path), JSON.stringify({ ...d, user, at: Date.now() }))
    // The newest MOST, at most.
    const all = keys().map((k) => {
      try { return [k, JSON.parse(sessionStorage.getItem(k) || '{}').at || 0] } catch { return [k, 0] }
    }).sort((a, b) => b[1] - a[1])
    for (const [k] of all.slice(MOST)) sessionStorage.removeItem(k)
  } catch { /* a draft is a convenience */ }
}

export function dropDraft(site, path) {
  try { sessionStorage.removeItem(keyOf(who(), site, path)) } catch { /* nothing kept */ }
}

export function dropAllDrafts() {
  try { for (const k of keys()) sessionStorage.removeItem(k) } catch { /* nothing kept */ }
}

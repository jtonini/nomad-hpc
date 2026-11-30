import { useState, useEffect, useCallback, useRef } from 'react'
import { sessionOf } from '@/lib/sessionKeeper'

// Answers are kept for this tab, per signed-in session (fix 43): a page opened
// again shows at once what it showed last and asks the server again behind it,
// instead of a spinner every time. An answer younger than FRESH_MS isn't asked
// for again; two parts of a page asking for the same thing share one request.
// Memory only: nothing is written to the browser's storage, and another
// session's answers are never shown (the key carries the session's token).
const FRESH_MS = 30 * 1000
const MAX_KEPT = 120
const kept = new Map()        // key -> { data, at }
const pending = new Map()     // key -> { gen, promise } of the parsed answer
// Counts the times what was kept was forgotten: an answer asked for before a
// change was saved may predate it, so it is neither kept nor shown.
let generation = 0

function keyOf(url) {
  let token = ''
  try { token = localStorage.getItem('nomad_token') || '' } catch { /* no storage */ }
  // The session, not its token: renewed every few minutes while in use (fix 77).
  return `${sessionOf(token) || token}\u0000${url}`
}

function keep(key, data) {
  kept.delete(key)
  kept.set(key, { data, at: Date.now() })
  while (kept.size > MAX_KEPT) kept.delete(kept.keys().next().value)
}

// The answer to url, and the generation it was asked for in.
function ask(url, key) {
  const going = pending.get(key)
  if (going && going.gen === generation) return going.promise
  const gen = generation
  const promise = (async () => {
    const res = await fetch(`/api${url}`)
    if (!res.ok) {
      // The server's own explanation when it gives one (a FastAPI detail):
      // "HTTP 503: Groups need nomad ..." rather than the bare code.
      let detail = null
      try {
        const body = await res.json()
        if (typeof body?.detail === 'string' && body.detail.trim()) detail = body.detail.trim().slice(0, 300)
      } catch { /* not JSON */ }
      const err = new Error(detail ? `HTTP ${res.status}: ${detail}` : `HTTP ${res.status}`)
      err.status = res.status
      throw err
    }
    const json = await res.json()
    if (gen === generation) keep(key, json)
    return { json, gen }
  })()
  pending.set(key, { gen, promise })
  promise.finally(() => {
    if (pending.get(key)?.promise === promise) pending.delete(key)
  }).catch(() => {})
  return promise
}

// What has been kept is dropped (signing out; a change the pages should see).
export function forgetAnswers() {
  kept.clear()
  pending.clear()
  generation += 1
}

export function useApi(url, options = {}) {
  const { refreshInterval, enabled = true } = options
  const start = url && enabled ? kept.get(keyOf(url)) : undefined
  const [data, setData] = useState(start ? start.data : null)
  const [loading, setLoading] = useState(!start && Boolean(url && enabled))
  const [error, setError] = useState(null)
  const urlRef = useRef(url)
  urlRef.current = url
  const asking = useRef(0)      // this hook's latest request: older answers are dropped

  const fetchData = useCallback(async () => {
    const asked = urlRef.current
    if (!asked || !enabled) {
      setLoading(false)
      return
    }
    const mine = ++asking.current
    const key = keyOf(asked)
    const had = kept.get(key)
    const current = () => urlRef.current === asked && asking.current === mine
    try {
      const { json, gen } = await ask(asked, key)
      if (!current()) return                     // the page moved on, or asked again
      if (gen !== generation) {
        // Asked before a change was saved: ask again rather than show it.
        fetchData()
        return
      }
      setData(json)
      setError(null)
    } catch (err) {
      if (!current()) return
      if (err.status === 401 || err.status === 403) {
        // No longer allowed to see it: what was kept goes, and the page says why.
        kept.delete(key)
        setData(null)
        setError(err.message)
      } else if (!had) {
        // With an answer on screen, a failed refresh keeps it rather than
        // replacing the page with an error.
        setError(err.message)
      }
    } finally {
      if (current()) setLoading(false)
    }
  }, [enabled])

  useEffect(() => {
    if (!url || !enabled) {
      setLoading(false)
      setData(null)
      return
    }
    const had = kept.get(keyOf(url))
    if (had) {
      setData(had.data)
      setError(null)
      setLoading(false)
      if (Date.now() - had.at >= FRESH_MS) fetchData()
    } else {
      setData(null)
      setLoading(true)
      fetchData()
    }

    if (refreshInterval) {
      const id = setInterval(fetchData, refreshInterval)
      return () => clearInterval(id)
    }
  }, [url, enabled, refreshInterval, fetchData])

  // refetch(): always asks (after a change was saved, say).
  return { data, loading, error, refetch: fetchData }
}

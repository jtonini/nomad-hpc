import { useCallback, useEffect, useRef, useState } from 'react'
import { Clock } from 'lucide-react'
import { backToOwnView } from '@/lib/session'
import { forgetAnswers } from '@/hooks/useApi'
import {
  endedWhy, expiresAt, hardEnd, keepGoing, noteActivity, rememberWhy, TOKEN, WARN_MS,
} from '@/lib/sessionKeeper'

// Sessions (fix 77): notes that the page is in use, renews the session while
// it is, warns two minutes before a page left alone is signed out (or before
// the session reaches its end, which nothing renews), and signs it out then
// -- its contents with it, not left on the screen. Only the person's own
// input counts as use: not loading a page, nor a page asking the server.
const EVENTS = ['pointerdown', 'keydown', 'wheel', 'touchstart', 'mousemove']

function signedOutHere() {
  // A View as (or PI view) that ran out: back to the administrator's own.
  if (backToOwnView()) return
  rememberWhy(endedWhy())
  forgetAnswers()
  try {
    localStorage.removeItem(TOKEN)
    localStorage.removeItem('nomad_user')
  } catch { /* gone with the page */ }
  window.location.reload()
}

const clock = (ms) => {
  const s = Math.max(0, Math.ceil(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function IdleWarning() {
  // { kind: 'warn' | 'ending', at: ms when it ends } while saying so
  const [shown, setShown] = useState(null)
  const [now, setNow] = useState(Date.now())
  const busy = useRef(false)

  const look = useCallback(async () => {
    if (busy.current) return
    busy.current = true
    try {
      const said = await keepGoing()
      setNow(Date.now())   // the count down from now, not from when the page was opened
      if (said === 'expired' || said === 'ended') signedOutHere()
      else if (said === 'warn') setShown({ kind: 'warn', at: expiresAt() })
      else if (said === 'ending') setShown({ kind: 'ending', at: Math.min(hardEnd(), expiresAt()) })
      else setShown(null)
    } catch {
      /* the server can't be reached: looked at again soon */
    } finally {
      busy.current = false
    }
  }, [])

  useEffect(() => {
    const used = () => noteActivity()
    for (const e of EVENTS) window.addEventListener(e, used, { passive: true, capture: true })
    const timer = window.setInterval(look, 15000)
    const seen = () => { if (document.visibilityState === 'visible') look() }
    document.addEventListener('visibilitychange', seen)
    look()
    return () => {
      for (const e of EVENTS) window.removeEventListener(e, used, { capture: true })
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', seen)
    }
  }, [look])

  // While saying so: the count down, and the end at its time even if nothing else looks.
  useEffect(() => {
    if (!shown) return undefined
    const tick = window.setInterval(() => {
      const t = Date.now()
      setNow(t)
      if (expiresAt() - t <= 0) signedOutHere()
      else if (shown.kind === 'warn' && expiresAt() - t > WARN_MS + 5000) setShown(null)   // renewed in another tab
    }, 1000)
    return () => window.clearInterval(tick)
  }, [shown])

  if (!shown) return null
  const left = (shown.kind === 'warn' ? expiresAt() : shown.at) - now
  const stay = () => { noteActivity(Date.now(), true); look() }
  return (
    <div role="alertdialog" aria-live="assertive"
         aria-label={shown.kind === 'warn' ? 'About to be signed out' : 'The session is about to end'}
         className="fixed inset-x-0 bottom-4 z-50 mx-auto flex w-[min(92vw,34rem)] flex-wrap items-center gap-3 rounded-lg border border-amber-500/40 bg-card px-4 py-3 text-sm shadow-lg">
      <Clock className="h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
      {shown.kind === 'warn' ? (
        <>
          <span className="flex-1">
            This page hasn&apos;t been used for a while: you&apos;ll be signed out in{' '}
            <b className="tabular-nums">{clock(left)}</b>.
          </span>
          <button type="button" onClick={stay} autoFocus
                  className="rounded-md bg-brand-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-brand-600">
            Stay signed in
          </button>
        </>
      ) : (
        <span className="flex-1">
          This session reaches its limit in <b className="tabular-nums">{clock(left)}</b>: save what you&apos;re
          doing, then sign in again.
        </span>
      )}
    </div>
  )
}

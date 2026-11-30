// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// A list and the detail of the item picked in it sit side by side from 1024 px
// (Tailwind's lg). Narrower, as on a phone, the two stack and the detail ended
// up below the whole list: there it opens right under the item instead, and
// the item is scrolled to the top of the screen.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

const QUERY = '(min-width: 1024px)'

const matches = () =>
  typeof window === 'undefined' || !window.matchMedia ? true : window.matchMedia(QUERY).matches

// True where list and detail sit side by side.
export function useWide() {
  const [wide, setWide] = useState(matches)
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined
    const m = window.matchMedia(QUERY)
    const on = () => setWide(m.matches)
    on()
    if (m.addEventListener) m.addEventListener('change', on)
    else m.addListener(on)
    return () => {
      if (m.removeEventListener) m.removeEventListener('change', on)
      else m.removeListener(on)
    }
  }, [])
  return wide
}

// Scroll a picked item to the top once the page has drawn its detail (and
// closed the one that was open above it, which moves everything up).
export function reveal(el) {
  if (!el) return
  requestAnimationFrame(() => el.scrollIntoView({ block: 'start', behavior: 'smooth' }))
}

// What a detail's token is while its data is being fetched.
export const LOADING = Symbol('loading')

// Scroll the picked item to the top again once its detail has arrived: near
// the end of a list the page is too short to bring it up until then. ``token``
// changes when the detail does: LOADING while it is fetched, then its data.
// ``initial``: an item already picked when the page opens (from a link).
// Returns [ref for the picked item, ask()]: call ask() when the person picks.
export function useRevealOnLoad(token, wide, initial = false) {
  const ref = useRef(null)
  const want = useRef(initial ? { seen: undefined } : null)
  useEffect(() => {
    const w = want.current
    if (!w || wide || token === LOADING || token === w.seen || !ref.current) return
    want.current = null
    reveal(ref.current)
  })
  const ask = () => { want.current = { seen: token } }
  return [ref, ask]
}

// Keep an item where it was on the screen (fix 118): when a detail above it
// closes, or its own opens, the page moves under the pointer otherwise. top:
// where the item was (getBoundingClientRect().top) before the change.
export function holdInPlace(el, top) {
  if (!el || !el.isConnected || !Number.isFinite(top)) return
  const moved = el.getBoundingClientRect().top - top
  if (Math.abs(moved) < 1) return
  let box = el.parentElement
  while (box && box !== document.body) {
    const { overflowY } = getComputedStyle(box)
    if ((overflowY === 'auto' || overflowY === 'scroll') && box.scrollHeight > box.clientHeight) break
    box = box.parentElement
  }
  const scroller = box && box !== document.body ? box : document.scrollingElement || document.documentElement
  scroller.scrollTop += moved
}

// A list whose picked item's details open under it on every screen (fix 125,
// shared since fix 150). Returns follow(event), called as the person picks:
// on a phone the item is scrolled to the top once its details load (ask from
// useRevealOnLoad); wider, it is kept where it was on the screen while the
// details above it close and its own open (and load: up to 3 s).
export function usePickedRow(wide, loading, ask) {
  const hold = useRef(null)
  useLayoutEffect(() => {
    const h = hold.current
    if (!h) return
    holdInPlace(h.row, h.top)
    if (!loading || Date.now() - h.at > 3000) hold.current = null
  })
  return (e) => {
    if (!wide) {
      ask?.()
      reveal(e.currentTarget)
    } else {
      hold.current = { row: e.currentTarget, top: e.currentTarget.getBoundingClientRect().top, at: Date.now() }
    }
  }
}

// The detail, opened under its item. className: more of its own (a width).
export function InlineDetail({ children, className = '' }) {
  return <div className={`border-t border-border bg-background/60 px-3 py-4 space-y-4 ${className}`}>{children}</div>
}

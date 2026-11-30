import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Info } from 'lucide-react'
import { cn } from '@/lib/utils'

// A small (i) beside a measure: what it measures, from what, over which
// window. Shown on hover, on keyboard focus and on tap (touch screens have no
// hover); the pointer can move onto the box to read or select it. Drawn in a
// portal with fixed coordinates, so the scrolling tables and rounded,
// overflow-hidden cards it sits in cannot clip it, and moved above its button
// when there is no room below. One open at a time.
const WIDTH = 288
const GAP = 6
const EDGE = 8
const LINGER_MS = 150
const OPENED = 'nomad:infotip-open'

export function InfoTip({ children, label = 'What this means', className }) {
  const button = useRef(null)
  const tip = useRef(null)
  const timer = useRef(null)
  const id = useId()
  const [anchor, setAnchor] = useState(null)
  const [pinned, setPinned] = useState(false)
  const [top, setTop] = useState(null)

  const cancelClose = () => { clearTimeout(timer.current); timer.current = null }
  const close = () => { cancelClose(); setAnchor(null); setPinned(false); setTop(null) }
  const closeSoon = () => { cancelClose(); timer.current = setTimeout(close, LINGER_MS) }
  const open = () => {
    cancelClose()
    const r = button.current?.getBoundingClientRect()
    if (!r) return
    window.dispatchEvent(new CustomEvent(OPENED, { detail: id }))
    setAnchor({ left: r.left, right: r.right, top: r.top, bottom: r.bottom })
  }

  // Below the button if it fits, else above it; a box taller than the
  // window scrolls inside itself.
  useLayoutEffect(() => {
    if (!anchor || !tip.current) return
    const h = tip.current.offsetHeight
    const below = anchor.bottom + GAP
    const room = window.innerHeight - EDGE
    setTop(below + h <= room ? below : Math.max(EDGE, anchor.top - GAP - h))
  }, [anchor])

  useEffect(() => {
    const onOther = (e) => { if (e.detail !== id) close() }
    window.addEventListener(OPENED, onOther)
    return () => { window.removeEventListener(OPENED, onOther); cancelClose() }
  }, [id])

  useEffect(() => {
    if (!anchor) return undefined
    const onKey = (e) => { if (e.key === 'Escape') close() }
    const onAway = (e) => {
      if (!button.current?.contains(e.target) && !tip.current?.contains(e.target)) close()
    }
    // The page scrolling under a fixed box would leave it pointing at
    // nothing; scrolling inside the box is fine.
    const onScroll = (e) => { if (!tip.current?.contains(e.target)) close() }
    window.addEventListener('keydown', onKey)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', close)
    document.addEventListener('pointerdown', onAway)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', close)
      document.removeEventListener('pointerdown', onAway)
    }
  }, [anchor])

  // clientWidth leaves out the scrollbar, so a box at the right edge is
  // not drawn under it.
  const viewport = document.documentElement.clientWidth || window.innerWidth
  const left = anchor
    ? Math.min(Math.max(EDGE, (anchor.left + anchor.right) / 2 - WIDTH / 2), viewport - WIDTH - EDGE)
    : 0

  return (
    <>
      <button
        type="button"
        ref={button}
        aria-label={label}
        aria-describedby={anchor ? id : undefined}
        aria-expanded={!!anchor}
        onMouseEnter={open}
        onMouseLeave={() => { if (!pinned) closeSoon() }}
        onFocus={open}
        onBlur={() => { if (!pinned) closeSoon() }}
        onClick={(e) => {
          e.stopPropagation()
          e.preventDefault()
          if (pinned) close()
          else { open(); setPinned(true) }
        }}
        className={cn(
          'inline-flex shrink-0 items-center justify-center rounded-full align-middle',
          // Brand-coloured and a little larger than the text around it: a grey
          // (i) at 14 px went unnoticed.
          'p-px text-brand-400/90 hover:text-brand-300 focus:outline-none',
          // On a touch screen the 18 px (i) is hard to hit; an invisible
          // margin makes it a 38 px target without moving anything (fix 43).
          "relative [@media(pointer:coarse)]:before:absolute [@media(pointer:coarse)]:before:-inset-2.5 [@media(pointer:coarse)]:before:content-['']",
          'focus-visible:ring-2 focus-visible:ring-brand-500',
          className,
        )}
      >
        <Info className="h-4 w-4" aria-hidden="true" />
      </button>
      {anchor && createPortal(
        <div
          ref={tip}
          id={id}
          role="tooltip"
          onMouseEnter={cancelClose}
          onMouseLeave={() => { if (!pinned) closeSoon() }}
          // A click in the box must not reach whatever the (i) sits in.
          onClick={(e) => e.stopPropagation()}
          style={{ position: 'fixed', left, top: top ?? anchor.bottom + GAP, width: WIDTH,
                   maxHeight: `calc(100vh - ${2 * EDGE}px)`, overflowY: 'auto',
                   visibility: top == null ? 'hidden' : 'visible' }}
          className={cn(
            'z-[100] rounded-md border border-border bg-popover px-3 py-2 shadow-lg',
            'text-left text-xs font-normal normal-case leading-relaxed tracking-normal text-popover-foreground',
          )}
        >
          {children}
        </div>,
        document.body,
      )}
    </>
  )
}

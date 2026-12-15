// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A long list in a box of its own (the Console's page rules): about a dozen
// rows tall, it scrolls inside, and a table's column names stay at its top
// (.scroll-box in index.css), so what follows the list stays near. Under it,
// when there is more than shows, a line says so. Not on a phone (under
// 640 px): a box that scrolls inside a screen that small is hard to scroll
// past, so there the list is as long as it is. ``open``: no limit (a row
// opened to its details needs the room). ``noteClassName``: the line's place,
// inside a card with no padding of its own (px-4, say).
import { useLayoutEffect, useRef, useState } from 'react'
import { cn } from '@/lib/utils'

export function ScrollBox({ children, label, rows = 12, rowRem = 2.6, open = false, className, noteClassName }) {
  const ref = useRef(null)
  const [more, setMore] = useState(false)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const check = () => setMore(el.scrollHeight - el.clientHeight - el.scrollTop > 8)
    check()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(check) : null
    ro?.observe(el)
    if (el.firstElementChild) ro?.observe(el.firstElementChild)
    el.addEventListener('scroll', check, { passive: true })
    return () => { ro?.disconnect(); el.removeEventListener('scroll', check) }
  }, [open])
  return (
    <div>
      <div ref={ref} role="region" aria-label={label} tabIndex={0}
           className={cn('scroll-box overflow-auto rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
                         !open && 'sm:max-h-[var(--box-h)]', className)}
           style={{ '--box-h': `${rows * rowRem + 3}rem` }}>
        {children}
      </div>
      {more && !open && (
        <p className={cn('mt-1.5 text-xs text-muted-foreground', noteClassName)}>More below: scroll inside the list.</p>
      )}
    </div>
  )
}

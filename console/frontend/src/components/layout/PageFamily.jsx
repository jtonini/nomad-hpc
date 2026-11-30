// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The pages of one kind, as tabs across the top of each of them (fix 57):
// the menu names the kind once (How I'm doing; Overview; Labs and groups),
// and these go between its pages. Nothing when the page has no family.
import { Link, useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { followPlace, useHere } from '@/hooks/useMenu'
import { familyOf } from '@/lib/nav'

export function PageFamily() {
  const { here } = useHere()
  const { pathname, search } = useLocation()
  const pages = familyOf(here, pathname, search)
  if (!pages.length) return null
  return (
    <nav aria-label={`${here.label}: its pages`} className="-mt-1 mb-4 flex flex-wrap gap-1 border-b border-border">
      {pages.map((pg) => (
        <Link key={pg.to} to={pg.to} aria-current={pg.current ? 'page' : undefined}
          onClick={() => followPlace(here.label, pg.to)}
          className={cn('-mb-px border-b-2 px-3 py-2 text-sm transition-colors',
            pg.current ? 'border-brand-500 font-medium text-foreground'
              : 'border-transparent text-muted-foreground hover:text-foreground')}>
          {pg.label}
        </Link>
      ))}
    </nav>
  )
}

// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// An administrator sees the Console as one person does (View as, fix 57;
// from a lab's or a course's page, fixes 60 and 61): read only, half an hour,
// in the audit log; someone who has never signed in too. Not for an
// administrator (who sees everything) nor oneself, and not while viewing.
import { Eye } from 'lucide-react'
import { currentUser, isAdmin, startViewAs, viewingAs } from '@/lib/session'

export const mayViewAs = () => isAdmin() && !viewingAs()

export function ViewAsButton({ user, admin, to, label, onError, children }) {
  const me = (currentUser()?.username || '').toLowerCase()
  if (!mayViewAs() || !user || admin || user.toLowerCase() === me) return null
  const go = () => startViewAs(user, to).catch((e) => onError?.(`${user}: ${e.message}`))
  if (children) {
    return (
      <button type="button" onClick={go} title={label || `See the Console as ${user} sees it: read only, for half an hour`}
              className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-accent">
        <Eye className="h-3.5 w-3.5" /> {children}
      </button>
    )
  }
  return (
    <button type="button" title={label || `View as ${user}: the Console as they see it, read only`}
            aria-label={label || `View as ${user}`} onClick={go}
            className="ml-1 inline-flex align-middle text-muted-foreground hover:text-foreground">
      <Eye className="h-3.5 w-3.5" />
    </button>
  )
}

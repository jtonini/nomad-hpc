import { Lock } from 'lucide-react'
import { isAdmin, isStaff } from '@/lib/session'

// Shown in place of a page the signed-in person may not use. Without it, a
// viewer who follows a link or types a URL gets a page whose every request is
// refused, which reads as broken or empty rather than as "not for you".
export function RestrictedNotice({ audience = 'operators and administrators' }) {
  return (
    <div className="mx-auto mt-16 max-w-md rounded-lg border border-border bg-card p-8 text-center">
      <Lock className="mx-auto h-6 w-6 text-muted-foreground" />
      <p className="mt-3 text-sm font-medium">This page is available to {audience}.</p>
      <p className="mt-1 text-sm text-muted-foreground">
        Your own jobs, how you're doing and your storage are under Me in the menu.
      </p>
    </div>
  )
}

export function StaffOnly({ children }) {
  return isStaff() ? children : <RestrictedNotice />
}

export function AdminOnly({ children }) {
  return isAdmin() ? children : <RestrictedNotice audience="administrators" />
}

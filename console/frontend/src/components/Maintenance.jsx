// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Declared maintenance on the pages (fix 93, nomad 1.37.0): a line at the top
// of every page for what is in maintenance and what is coming, and a grey tag
// beside a site in place of "not reporting". Grey on purpose: a planned
// outage is something to know, not an alarm.
import { Wrench } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useApi } from '@/hooks/useApi'
import { bannerLine, bannerWindows, bySite, tagText } from '@/lib/maintenance'

// What is declared, asked once a minute; nothing while it can't be read (the pages are as before).
export function useMaintenance() {
  const { data } = useApi('/maintenance', { refreshInterval: 60000 })
  const windows = Array.isArray(data?.windows) ? data.windows : []
  return { windows, bySite: bySite(windows) }
}

// The line at the top of every page.
export function MaintenanceBanner() {
  const { windows } = useMaintenance()
  const shown = bannerWindows(windows)
  if (!shown.length) return null
  const now = new Date()
  return (
    <div role="status" className="border-b border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground sm:px-6">
      <ul className="space-y-0.5">
        {shown.map((w) => (
          <li key={`${w.site}:${w.status}:${w.start}`} className="flex items-start gap-2">
            <Wrench className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {bannerLine(w, now)}
              {w.by ? <span className="opacity-70"> (declared by {w.by})</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

// Beside a site's name: its window in a few words; nothing when it has none.
export function MaintenanceTag({ window: w, className }) {
  if (!w) return null
  return (
    <span className={cn('inline-flex items-center gap-1 text-xs text-muted-foreground', className)}
          title="Declared on the hub (nomad maintenance): alerts about it are held meanwhile.">
      <Wrench className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {tagText(w, new Date())}
    </span>
  )
}

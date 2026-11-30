// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// The sites the hub gathers: nomad.toml's [hub] (read-only here; sites are
// set there) and how each one's last `nomad sync` went. Replaces the old
// Servers page, whose list of clusters to reach over ssh the hub made
// unnecessary; that list is linked at the bottom only while it still has a
// database for the header's switcher (fix 94). Under Admin, Checks (fix 94):
// it checks that the data comes in. A site in declared maintenance (nomad
// maintenance, 1.37) is grey, with its window, in place of red (fix 94).
import { MachineNote } from '@/components/common/MachineName'
import { Link } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { Server, Loader2, AlertTriangle, CheckCircle2, XCircle, ArrowRight, ChevronRight, Wrench } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { siteLink } from '@/lib/dashLinks'
import { useMaintenance } from '@/components/Maintenance'
import { tagText } from '@/lib/maintenance'
import { comingBySite, otherSources, syncState } from '@/lib/sites'

const ago = (h) => (h == null ? 'never' : h < 1 ? `${Math.max(1, Math.round(h * 60))} min ago`
  : h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} days ago`)

const KIND = { hpc: 'Slurm cluster', workstation: 'workstations and servers' }

// A site's name opens what it gathers (fix 53): a cluster's nodes, a
// workstation site's machines on Diagnostics.
const STATE = {
  ok: { tone: 'text-emerald-400', icon: CheckCircle2 },
  late: { tone: 'text-amber-400', icon: AlertTriangle },
  down: { tone: 'text-red-400', icon: XCircle },
  maintenance: { tone: 'text-muted-foreground', icon: Wrench },
}

function SiteRow({ s, window: w, coming }) {
  const state = syncState(s, w)
  const { tone, icon: Icon } = STATE[state]
  const held = state === 'maintenance'
  const now = new Date()
  const to = siteLink(s)
  return (
    <tr className="border-b border-border last:border-0 align-top">
      <td className="px-4 py-3">
        {to ? (
          <Link to={to} title={s.kind === 'hpc' ? `${s.name}'s nodes` : `${s.name}'s machines, on Diagnostics`}
                className="group inline-flex items-center gap-1 font-medium hover:text-brand-400">
            {s.name}<ChevronRight className="h-3.5 w-3.5 text-muted-foreground group-hover:text-brand-400" />
          </Link>
        ) : <div className="font-medium">{s.name}</div>}
        <MachineNote name={s.name} className="text-xs text-muted-foreground" />
        <div className="text-xs text-muted-foreground font-mono">
          {s.removed ? 'no longer in nomad.toml' : s.local ? 'this machine' : `${s.user ? `${s.user}@` : ''}${s.host}`}
        </div>
      </td>
      <td className="px-4 py-3 text-xs text-muted-foreground">
        {KIND[s.kind] || s.kind || '—'}
        {s.partitions && <div className="mt-0.5 truncate max-w-[260px]" title={s.partitions}>partitions: {s.partitions}</div>}
        {s.filesystems && <div className="mt-0.5 truncate max-w-[260px]" title={s.filesystems}>filesystems: {s.filesystems}</div>}
      </td>
      <td className="px-4 py-3">
        <div className={cn('flex items-center gap-1.5 text-sm', tone)}>
          <Icon className="h-4 w-4" />
          {ago(s.hours_since_success)}
        </div>
        {w && (
          <div className="mt-1 flex items-start gap-1 text-xs text-muted-foreground max-w-[360px]">
            {!held && <Wrench className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
            <span>{tagText(w, now)}</span>
          </div>
        )}
        {s.error && (
          <div className={cn('mt-1 text-xs max-w-[360px]', held ? 'text-muted-foreground' : 'text-red-400')}>
            {held ? `Last attempt: ${s.error}` : s.error}
          </div>
        )}
        {s.source === 'cache' && !s.error && (
          <div className="mt-1 text-xs text-muted-foreground max-w-[360px]">not reached at the last sync; its last copy was used</div>
        )}
        {coming && (
          <div className="mt-1 flex items-start gap-1 text-xs text-muted-foreground max-w-[360px]">
            <Wrench className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{tagText(coming, now)}</span>
          </div>
        )}
      </td>
      <td className="px-4 py-3 text-right text-xs tabular-nums text-muted-foreground">
        {s.records != null ? s.records.toLocaleString() : '—'}
      </td>
    </tr>
  )
}

export function SitesPage() {
  const { data, loading, error } = useApi('/clusters/sites', { refreshInterval: 60000 })
  // Declared maintenance (fix 94): each site's window now, and the next one coming.
  const { windows, bySite: inMaintenance } = useMaintenance()
  const coming = comingBySite(windows)
  // The old Clusters page, only while it has a database for the header's switcher.
  const sources = useApi('/clusters/available')
  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading sites...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }
  const sites = data?.sites || []
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Server className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Sites</h1>
        <span className="text-sm text-muted-foreground">what the hub gathers, and how the last sync went</span>
      </div>

      {data?.problem && (
        <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-sm">{data.problem}</div>
      )}

      {sites.length === 0 ? (
        <div className="rounded-lg border border-border bg-card p-8 text-center text-sm text-muted-foreground">
          No sites: the hub's nomad.toml has no [hub] sites.
        </div>
      ) : (
        <div className="rounded-lg border border-border bg-card overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/50 text-xs text-muted-foreground">
                <th className="text-left font-medium px-4 py-2">Site</th>
                <th className="text-left font-medium px-4 py-2">What it is</th>
                <th className="text-left font-medium px-4 py-2">
                  <span className="inline-flex items-center gap-1">Last good sync
                    <InfoTip label="What the sync status means">
                      When `nomad sync` on the hub last brought this site's data up to date (it runs
                      every 20 minutes; since nomad 1.17 it takes only what changed at the site, before
                      that a copy of its whole database). Green: within the hour. Amber: within a day.
                      Red: longer, or never; the error is the one the last attempt gave. Grey: not
                      synced lately, but the site is in a declared maintenance window, or the hour after
                      it for it to come back (alerts about it are held meanwhile). A site's name opens
                      what it gathers: a cluster's nodes, a workstation site's machines.
                    </InfoTip>
                  </span>
                </th>
                <th className="text-right font-medium px-4 py-2">Records</th>
              </tr>
            </thead>
            <tbody>
              {sites.map((s) => (
                <SiteRow key={s.name} s={s} window={inMaintenance[s.name]} coming={coming[s.name]} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="text-xs text-muted-foreground">
        Sites are set in the hub's nomad.toml, under [hub]; this page only reads it.
        {data?.combined_db && <> The combined database is <span className="font-mono">{data.combined_db}</span>.</>}
        {' '}A site taken down on purpose is declared on the hub, so its alerts are held and the pages say
        so: <span className="font-mono">nomad maintenance start SITE --until WHEN --reason WHY --apply</span>.
      </p>
      {otherSources(sources.data?.clusters) && (
        <Link to="/clusters" className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
          Older setup: databases the Console can switch to <ArrowRight className="h-3 w-3" />
        </Link>
      )}
    </div>
  )
}

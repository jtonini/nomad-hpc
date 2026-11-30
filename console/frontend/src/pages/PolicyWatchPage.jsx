// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The policy watch (nomad 1.19+): what the watch found on the clusters' login
// and compute nodes and on the GPU workstations (1.21), for operators and
// administrators. Read-only -- it never changes anything. The rows come from
// nomad's policy_findings, synced from every site to the hub.
import { useState } from 'react'
import { useApi } from '@/hooks/useApi'
import {
  ShieldAlert, Loader2, AlertTriangle, AlertCircle, Info,
} from 'lucide-react'
import { cn } from '@/lib/utils'

const SEVERITY = {
  critical: { border: 'border-red-500/30 bg-red-500/10', icon: AlertCircle, color: 'text-red-500', badge: 'bg-red-500/20 text-red-400' },
  warning: { border: 'border-amber-500/30 bg-amber-500/10', icon: AlertTriangle, color: 'text-amber-500', badge: 'bg-amber-500/20 text-amber-400' },
  info: { border: 'border-blue-500/30 bg-blue-500/10', icon: Info, color: 'text-blue-500', badge: 'bg-blue-500/20 text-blue-400' },
}

const when = (ts) => {
  if (!ts) return '—'
  const d = new Date(String(ts).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? String(ts)
    : d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

// What follows the kind on the line: the program, its port, and where an ssh forward goes.
function extra(f) {
  if (f.kind === 'escalation') return f.program ? ` ${f.program}` : ''
  if (f.kind === 'auth_failures') return f.detail ? ` (${f.detail} attempts)` : ''
  const d = f.detail && /^\d+$/.test(String(f.detail)) ? ` port ${f.detail}`
    : f.detail ? ` ${f.detail}` : ''
  let r = ''
  if (f.verified) r = ', verified'
  else if (f.reach === 'outside') r = ', connects outside'
  else if (f.reach === 'campus') r = ', on campus'
  else if (f.reach === 'inside') r = ', stays inside'
  else if (f.reach === 'ephemeral') r = ' (an ephemeral port)'
  return `${f.program ? ' ' + f.program : ''}${d}${r}`
}

function Finding({ f }) {
  const st = SEVERITY[f.severity] || SEVERITY.warning
  const Icon = st.icon
  const where = (f.site ? `${f.site}:` : '') + (f.host || '?')
  return (
    <div className={cn('rounded-lg border p-3', st.border)}>
      <div className="flex items-start gap-3">
        <Icon className={cn('h-5 w-5 mt-0.5 shrink-0', st.color)} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className={cn('rounded px-1.5 py-0.5 text-xs font-medium', st.badge)}>{f.severity}</span>
            {f.now && <span className="rounded px-1.5 py-0.5 text-xs bg-emerald-500/20 text-emerald-400">in the last sweep</span>}
            <span className="font-mono text-sm text-foreground">{where}</span>
            <span className="text-sm text-muted-foreground">{f.user || (f.uid != null ? `uid ${f.uid}` : '?')}</span>
          </div>
          <div className="mt-1 text-sm text-foreground">
            {f.what}<span className="text-muted-foreground">{extra(f)}</span>
          </div>
          {f.note && <div className="mt-0.5 text-xs text-muted-foreground">{f.note}</div>}
          <div className="mt-1 text-xs text-muted-foreground">
            first {when(f.first_seen)} · last {when(f.last_seen)}
            {f.sweeps != null ? ` · ${f.sweeps} sweep${f.sweeps === 1 ? '' : 's'}` : ''}
            {f.role ? ` · ${f.role}` : ''}
          </div>
        </div>
      </div>
    </div>
  )
}

export function PolicyWatchPage() {
  const [all, setAll] = useState(false)
  const { data, loading, error } = useApi(`/watch/?all=${all}`, { refreshInterval: 30000 })

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading the policy watch…</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const findings = data?.findings || []
  const counts = data?.counts || {}

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <ShieldAlert className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Policy watch</h1>
        <label className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer select-none">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
          Also what is only listed (AI agents, GPU use, job bursts, ports on compute nodes)
        </label>
      </div>

      <p className="text-sm text-muted-foreground max-w-3xl">
        What the watch found on the clusters' login and compute nodes and on the GPU workstations — tunnels, ssh
        reverse forwards and SOCKS proxies, VS Code tunnels, miners, relays, services open to the network, a process
        that reached root outside the usual path, AI-agent programs, GPUs served to the network, heavy use of a login
        node, and job-submission patterns (bursts, fail-fast, cancel/resubmit loops). These are signs for you to
        judge, not verdicts: an admin's own tunnel, a sanctioned service or a research server may be fine. It reads;
        it never stops anything.
      </p>

      {data && data.available === false ? (
        <div className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">
          {data.message}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap gap-2 text-sm">
            {['critical', 'warning', 'info'].map((s) => (
              counts[s] ? (
                <span key={s} className={cn('rounded px-2 py-1 text-xs font-medium', (SEVERITY[s] || SEVERITY.warning).badge)}>
                  {counts[s]} {s}
                </span>
              ) : null
            ))}
          </div>
          {findings.length === 0 ? (
            <div className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">
              Nothing found in the last {data?.days ?? 7} days{all ? '.' : ' (tick the box above to also see what is only listed).'}
            </div>
          ) : (
            <div className="space-y-2">
              {findings.map((f, i) => <Finding key={i} f={f} />)}
            </div>
          )}
        </>
      )}
    </div>
  )
}

export default PolicyWatchPage

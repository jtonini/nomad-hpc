import { useRef, useState } from 'react'
import { useApi } from '@/hooks/useApi'
import {
  Activity, Loader2, AlertTriangle, Clock, User, Search,
  LogIn, Settings, Server, Database, Terminal, Trash2, SquareTerminal, Download,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

const ACTION_ICONS = {
  login: LogIn,
  logout: LogIn,
  login_failed: LogIn,
  sso_refused: LogIn,
  settings_change: Settings,
  cluster_add: Server,
  cluster_delete: Trash2,
  cluster_test: Server,
  cluster_sync: Database,
  remote_command: Terminal,
  cluster_switch: Database,
  action_run: SquareTerminal,
  action_end: SquareTerminal,
  action_cancel: SquareTerminal,
  action_download: Download,
}

const ACTION_COLORS = {
  login: 'text-emerald-400',
  login_failed: 'text-red-400',
  sso_refused: 'text-red-400',
  cluster_add: 'text-brand-400',
  cluster_delete: 'text-red-400',
  cluster_sync: 'text-blue-400',
  remote_command: 'text-amber-400',
  action_run: 'text-brand-400',
  action_end: 'text-brand-400',
  action_cancel: 'text-amber-400',
}

// The log keeps SQLite's CURRENT_TIMESTAMP: UTC, written without a zone
// ("2026-12-05 02:12:32"), which a browser reads as its own local time (so
// an entry east of UTC was "just now" for hours, then hours too recent).
function when(timestamp) {
  const t = String(timestamp || '')
  return new Date(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(t) ? `${t.replace(' ', 'T')}Z` : t)
}

function timeAgo(timestamp) {
  if (!timestamp) return ''
  const diff = (Date.now() - when(timestamp).getTime()) / 1000
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

// An entry's details as words: "method: demo · why: wrong password".
const detailWords = (d) => Object.entries(d)
  .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
  .join(' · ').slice(0, 160)

export function ActivityPage() {
  const [filter, setFilter] = useState('')
  const { data, loading, error } = useApi('/activity/?limit=100', { refreshInterval: 10000 })
  const { data: statsData } = useApi('/activity/stats')

  const entries = (data?.entries || []).filter(e => {
    if (!filter) return true
    return (e.action || '').includes(filter) ||
           (e.user || '').includes(filter) ||
           (e.target || '').includes(filter)
  })

  const stats = statsData || {}
  // Tab (1.81.1) finishes an action, a person or a target from the log shown.
  const box = useRef(null)
  const tab = useTabComplete((t) => completeFrom((data?.entries || []).flatMap((e) => [e.action, e.user, e.target]), t), setFilter)
  const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading activity...</div>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Activity className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Audit log</h1>
        <span className="ml-auto text-xs text-muted-foreground flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
          Auto-refresh 10s
        </span>
      </div>

      {/* Stats */}
      {stats.total > 0 && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="rounded-lg border border-border bg-card p-3">
            <div className="text-xs text-muted-foreground">Total Actions</div>
            <div className="text-xl font-bold mt-0.5">{stats.total}</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-3">
            <div className="text-xs text-muted-foreground">Action Types</div>
            <div className="text-xl font-bold mt-0.5">{Object.keys(stats.actions || {}).length}</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-3">
            <div className="text-xs text-muted-foreground">Active Users</div>
            <div className="text-xl font-bold mt-0.5">{(stats.recent_users || []).length}</div>
          </div>
          <div className="rounded-lg border border-border bg-card p-3">
            <div className="text-xs text-muted-foreground">Most Common</div>
            <div className="text-sm font-medium mt-1">
              {Object.entries(stats.actions || {}).sort((a, b) => b[1] - a[1])[0]?.[0] || '—'}
            </div>
          </div>
        </div>
      )}

      {/* Filter */}
      <div className="flex flex-wrap items-center gap-2">
        <Search className="h-4 w-4 text-muted-foreground" />
        <input
          ref={box}
          value={filter}
          onChange={e => { setFilter(e.target.value); tab.clear() }}
          onKeyDown={tab.onKeyDown}
          aria-label="Filter by action, person or target (Tab finishes a name)"
          placeholder="Filter by action, person or target (Tab finishes a name)"
          className="flex-1 rounded-md border border-border px-3 py-2 text-sm"
          style={inputStyle}
        />
        <TabChoices tab={tab} input={box} className="pl-6" />
      </div>

      {/* Activity list */}
      {entries.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border p-12 text-center">
          <Activity className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
          <h3 className="text-sm font-medium">No activity recorded yet</h3>
          <p className="text-xs text-muted-foreground mt-1">
            Actions like logins, cluster changes, and commands will appear here.
          </p>
        </div>
      ) : (
        <div className="rounded-lg border border-border bg-card overflow-hidden">
          <div className="divide-y divide-border">
            {entries.map((entry) => {
              const Icon = ACTION_ICONS[entry.action] || Activity
              const color = ACTION_COLORS[entry.action] || 'text-muted-foreground'

              let details = null
              try {
                details = typeof entry.details === 'string' ? JSON.parse(entry.details) : entry.details
              } catch { details = null }

              return (
                // One line each (the page rules): what, on what, its details as
                // words ("method: demo"), then who and when.
                <div key={entry.id} className="flex items-center gap-3 px-4 py-2 hover:bg-muted/30 transition-colors">
                  <Icon className={cn('h-4 w-4 shrink-0', color)} />
                  <div className="flex min-w-0 flex-1 items-baseline gap-2">
                    <span className="shrink-0 text-sm font-medium">{entry.action}</span>
                    {entry.target && (
                      <span className="shrink-0 text-xs text-muted-foreground">{entry.target}</span>
                    )}
                    {details && Object.keys(details).length > 0 && (
                      <span className="min-w-0 truncate text-xs text-muted-foreground" title={JSON.stringify(details)}>
                        · {detailWords(details)}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <div className="flex items-center gap-1 text-xs text-muted-foreground">
                      <User className="h-3 w-3" />
                      {entry.user || 'system'}
                    </div>
                    <div className="flex items-center gap-1 text-xs text-muted-foreground"
                         title={entry.timestamp ? when(entry.timestamp).toLocaleString() : undefined}>
                      <Clock className="h-3 w-3" />
                      {timeAgo(entry.timestamp)}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

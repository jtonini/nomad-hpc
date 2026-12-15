import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import {
  Bell, Loader2, AlertTriangle, AlertCircle, Info, CheckCircle2,
  Server, Cpu, HardDrive, Network, Zap, ChevronDown, ChevronRight, Wrench,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { currentUser, isAdmin } from '@/lib/session'
import { alertLink, alertLinkWords } from '@/lib/dashLinks'
import { FilesystemHistory } from '@/components/FilesystemHistory'
import { useMaintenance } from '@/components/Maintenance'
import { tagText } from '@/lib/maintenance'
import { linkFor, mailWords, sourceWords, stateWords } from '@/lib/sentAlerts'

// A card's colour on its left edge, its icon and its word (the page rules: a
// page of alerts tinted all over reads as one alarm; the edge still sorts them).
const SEVERITY_STYLES = {
  critical: { bg: 'bg-card border-border border-l-4 border-l-red-500', icon: AlertCircle, iconColor: 'text-red-500', badge: 'bg-red-500/20 text-red-400' },
  warning: { bg: 'bg-card border-border border-l-4 border-l-amber-500', icon: AlertTriangle, iconColor: 'text-amber-500', badge: 'bg-amber-500/20 text-amber-400' },
  info: { bg: 'bg-card border-border border-l-4 border-l-blue-500', icon: Info, iconColor: 'text-blue-500', badge: 'bg-blue-500/20 text-blue-400' },
}

const CATEGORY_ICONS = {
  node: Server,
  jobs: Cpu,
  memory: Cpu,
  gpu: Zap,
  storage: HardDrive,
  network: Network,
}

const when = (ts) => {
  if (!ts) return '—'
  const d = new Date(String(ts).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? String(ts)
    : d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

// What nomad itself raised about the same thing: each episode of the
// condition, from its alert log (fix 53).
function Episodes({ episodes, kind }) {
  if (episodes === undefined) {
    return <p className="text-xs text-muted-foreground">No history: nomad's alert log isn't in this database.</p>
  }
  if (episodes === null) {
    return (
      <p className="text-xs text-muted-foreground">
        {kind === 'network'
          ? "No history here: nomad's alert log doesn't name the path a network alert is about."
          : 'No history here: this alert is worked out afresh from the jobs that ended in the last 7 days.'}
      </p>
    )
  }
  if (!episodes.length) {
    return <p className="text-xs text-muted-foreground">nomad's alert log has no earlier episode of this.</p>
  }
  return (
    <ul className="space-y-1.5">
      {episodes.map((e, i) => (
        <li key={i} className="text-xs">
          <span className="text-foreground">{when(e.first_seen)} to {when(e.last_seen)}</span>
          <span className="text-muted-foreground">
            {' · '}{e.severity}{e.worst_seen && e.worst_seen !== e.severity ? ` (at worst ${e.worst_seen})` : ''}
            {e.raised_count != null ? ` · sent ${e.raised_count} time${e.raised_count === 1 ? '' : 's'}` : ''}
            {e.last_raised ? `, last ${when(e.last_raised)}` : ''}
            {e.source ? ` · ${e.source}` : ''}
          </span>
          {e.message && <div className="text-muted-foreground truncate" title={e.message}>{e.message}</div>}
        </li>
      ))}
    </ul>
  )
}

function AlertDetail({ alert, to }) {
  const c = alert.concerns || {}
  const site = c.site && c.site !== 'unknown' ? c.site : null
  return (
    <div className="mt-3 space-y-3 border-t border-border/60 pt-3">
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {to ? (
          <Link to={to} className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
            {alertLinkWords(alert)}<ChevronRight className="h-3 w-3" />
          </Link>
        ) : c.kind === 'site' ? (
          <p className="text-xs text-muted-foreground">The site's syncs are on Sites (under Checks), for admins.</p>
        ) : null}
        {/* How the site has been doing, and where it is heading (fix 128); a single site's own alerts name none. */}
        <Link to={site || alert.site ? `/insights?site=${encodeURIComponent(site || alert.site)}` : '/insights'}
              className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
          How {site || alert.site || 'this site'} has been doing (Trends)<ChevronRight className="h-3 w-3" />
        </Link>
      </div>
      {c.kind === 'filesystem' && c.paths?.length > 0 && (
        <div className="rounded-md border border-border bg-card p-3">
          <FilesystemHistory site={site} path={c.paths[0]} compact
                             note="Who holds its space, where nomad-storage.sh reads it: Diagnostics > Storage." />
        </div>
      )}
      <div>
        <div className="mb-1 text-xs font-medium">History</div>
        <Episodes episodes={alert.episodes} kind={c.kind} />
      </div>
    </div>
  )
}

const SENT_SHOWN = 8

// What nomad itself sent (fix 130, nomad 1.49.0): the alerts that reach staff
// by email, and those held because they passed within their wait, each
// condition once, still seen or over. The list above is worked out afresh
// from the latest readings; these are nomad's own.
function SentAlerts() {
  const { data, error } = useApi('/alerts/sent', { refreshInterval: 60000 })
  const [all, setAll] = useState(false)
  if (error) return <p className="text-xs text-muted-foreground">What nomad sent can't be read just now.</p>
  if (!data) return null
  const rows = data.conditions || []
  const shown = all ? rows : rows.slice(0, SENT_SHOWN)
  const still = rows.filter((r) => r.now).length
  return (
    <section className="space-y-2 pt-2" aria-labelledby="sent-title">
      <h2 id="sent-title" className="text-base font-semibold">
        What nomad sent, the last {data.days} days
        {rows.length > 0 && <span className="ml-2 text-xs font-normal text-muted-foreground">
          {rows.length} {rows.length === 1 ? 'thing' : 'things'}, {still} still seen</span>}
      </h2>
      <p className="max-w-3xl text-xs text-muted-foreground">
        The list above is worked out from each site’s latest readings. These are nomad’s own alerts, the ones that
        reach staff by email, and those it held because they passed on their own within their wait: each once,
        whether it is still seen (in the last {data.still_minutes} minutes), how long it lasted, and how often.
        {!data.episodes_kept && ' What passes without an email is kept from nomad 1.49.0 on.'}
      </p>
      {!rows.length ? (
        <p className="text-sm text-muted-foreground">Nothing in the last {data.days} days.</p>
      ) : (
        <ul className="max-w-5xl divide-y divide-border rounded-lg border border-border">
          {shown.map((r, i) => {
            const link = linkFor(r)
            return (
              <li key={`${r.site}:${r.source}:${r.host}:${r.subject}:${i}`} className="flex gap-3 p-3">
                <span aria-hidden="true" className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full',
                  r.severity === 'critical' ? 'bg-red-500' : r.severity === 'warning' ? 'bg-amber-500' : 'bg-blue-500')} />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span className="text-sm font-medium">
                      {r.site ? `${r.site}: ` : ''}{sourceWords(r.source)}{r.host && r.host !== r.site ? `, ${r.host}` : ''}
                      {String(r.subject || '').startsWith('/') ? ` ${r.subject}` : ''}
                    </span>
                    <span className={cn('rounded-full px-1.5 py-0.5 text-[12px] font-medium',
                      r.now ? 'bg-amber-500/20 text-amber-700 dark:text-amber-400' : 'bg-muted text-muted-foreground')}>
                      {r.now ? 'still seen' : 'over'}
                    </span>
                    {r.severity && <span className="text-[12px] text-muted-foreground">{r.severity}</span>}
                  </div>
                  {r.message && <p className="line-clamp-2 text-xs text-muted-foreground" title={r.message}>{r.message}</p>}
                  <p className="text-xs text-muted-foreground">{[stateWords(r), mailWords(r)].filter(Boolean).join(' · ')}</p>
                  {link && (
                    <Link to={link.to} className="inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
                      {link.words}<ChevronRight className="h-3 w-3" />
                    </Link>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {rows.length > SENT_SHOWN && (
        <button type="button" onClick={() => setAll(!all)} className="text-xs text-brand-400 hover:underline">
          {all ? 'Show fewer' : `Show all ${rows.length}`}
        </button>
      )}
    </section>
  )
}

export function AlertsPage() {
  const [open, setOpen] = useState(null)
  const admin = isAdmin()
  const me = currentUser()?.username
  const { data, loading, error } = useApi('/alerts/', { refreshInterval: 10000 })
  // A site in declared maintenance (fix 93): what is listed about it is shown in grey, with its window.
  // (What nomad raises about it meanwhile is held; what it sent before the window is not taken back.)
  const { bySite: inMaintenance } = useMaintenance()

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading alerts...</div>
  }

  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const { alerts, counts, not_monitored: notMonitored = [] } = data

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Bell className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Alerts</h1>
        <span className="ml-auto text-xs text-muted-foreground flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
          Auto-refresh 10s
        </span>
      </div>
      <p className="-mt-4 text-sm text-muted-foreground">
        What needs attention now, at every site. How each site has been doing over a period, and where it is
        heading: <Link to="/insights" className="text-brand-400 hover:underline">Trends</Link>.
      </p>

      {/* Summary */}
      <div className="flex gap-3">
        {counts.critical > 0 && (
          <div className="flex items-center gap-2 rounded-md bg-red-500/10 border border-red-500/30 px-3 py-1.5 text-sm">
            <AlertCircle className="h-4 w-4 text-red-500" />
            <span className="font-medium text-red-400">{counts.critical} critical</span>
          </div>
        )}
        {counts.warning > 0 && (
          <div className="flex items-center gap-2 rounded-md bg-amber-500/10 border border-amber-500/30 px-3 py-1.5 text-sm">
            <AlertTriangle className="h-4 w-4 text-amber-500" />
            <span className="font-medium text-amber-400">{counts.warning} warnings</span>
          </div>
        )}
        {counts.info > 0 && (
          <div className="flex items-center gap-2 rounded-md bg-blue-500/10 border border-blue-500/30 px-3 py-1.5 text-sm">
            <Info className="h-4 w-4 text-blue-500" />
            <span className="font-medium text-blue-400">{counts.info} info</span>
          </div>
        )}
        {counts.total === 0 && notMonitored.length === 0 && (
          <div className="flex items-center gap-2 rounded-md bg-emerald-500/10 border border-emerald-500/30 px-3 py-1.5 text-sm">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            <span className="font-medium text-emerald-400">No active alerts</span>
          </div>
        )}
      </div>

      {/* What this page cannot see. Stated plainly: an absent category means
          no collector is reporting it, not that everything there is fine. */}
      {notMonitored.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Not monitored: {notMonitored.join(', ')} — no collector is reporting
          this data, so these categories are not being checked.
        </p>
      )}

      {alerts.length > 0 && (
        <p className="text-xs text-muted-foreground -mt-3">
          Click an alert for its history (what nomad raised about the same thing, and when) and a way to what it concerns.
        </p>
      )}

      {/* Alert list: each opens its detail (fix 53). Kept open across the
          10-second refresh by its title. */}
      <div className="space-y-2">
        {alerts.map((alert, i) => {
          const style = SEVERITY_STYLES[alert.severity] || SEVERITY_STYLES.info
          const SevIcon = style.icon
          const CatIcon = CATEGORY_ICONS[alert.category] || Info
          const key = alert.title
          const isOpen = open === key
          const to = alertLink(alert, { role: 'staff', admin, me })
          const held = alert.site ? inMaintenance[alert.site] : null
          return (
            <div key={`${key}:${i}`} className={cn('rounded-lg border', held ? 'border-border border-l-4 bg-muted/30' : style.bg)}>
              <button type="button" onClick={() => setOpen(isOpen ? null : key)} aria-expanded={isOpen}
                      className="flex w-full items-start gap-3 p-4 text-left rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500">
                <SevIcon className={cn('h-5 w-5 shrink-0 mt-0.5', style.iconColor)} />
                <div className="flex-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2 mb-1">
                    <span className="text-sm font-medium">{alert.title}</span>
                    <span className={cn('text-[12px] font-medium px-1.5 py-0.5 rounded-full', style.badge)}>
                      {alert.severity}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">{alert.detail}</p>
                  {held && (
                    <p className="mt-1 flex items-start gap-1 text-xs text-muted-foreground">
                      <Wrench className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{alert.site}: {tagText(held, new Date())}. New alerts about it are held meanwhile.</span>
                    </p>
                  )}
                </div>
                <CatIcon className="h-4 w-4 text-muted-foreground shrink-0" />
                <ChevronDown className={cn('h-4 w-4 text-muted-foreground shrink-0 transition-transform', isOpen && 'rotate-180')} />
              </button>
              {isOpen && <div className="px-4 pb-4 -mt-3 sm:pl-12"><AlertDetail alert={alert} to={to} /></div>}
            </div>
          )
        })}
      </div>

      <SentAlerts />
    </div>
  )
}

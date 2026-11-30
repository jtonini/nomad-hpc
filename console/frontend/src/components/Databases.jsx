// nomad's own databases at every site (fix 143, nomad 1.61.0): staff only.
// Each one's size, growth a day over the last week, the free space inside it
// (what `nomad db vacuum` gives back) and on its disk, how long until that
// disk is full at the database's own growth, old copies and empty ones
// (`nomad db tidy`), and the tables writing the most rows a day.
import { Database, Loader2 } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { fmtBytes, fullIn } from '@/lib/databases'

const ROLE = { site: 'site', hub: 'hub', helper: 'helper', other: 'other', 'old copy': 'old copy', empty: 'empty' }

export function Databases() {
  const { data, loading } = useApi('/infrastructure/databases')
  if (loading) {
    return <div className="flex items-center text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin mr-2" /> Loading databases...</div>
  }
  if (!data) return null
  if (!data.available) {
    return (
      <section className="rounded-lg border border-border p-4">
        <h2 className="text-base font-semibold flex items-center gap-2"><Database className="h-4 w-4 text-brand-500" /> nomad&apos;s databases</h2>
        <p className="mt-1 text-sm text-muted-foreground">{data.why}</p>
      </section>
    )
  }
  const dbs = data.databases || []
  const tidy = dbs.filter((d) => d.role === 'old copy' || d.role === 'empty')
  return (
    <section className="rounded-lg border border-border p-4 space-y-3">
      <div className="flex items-center gap-2">
        <Database className="h-4 w-4 text-brand-500" />
        <h2 className="text-base font-semibold">nomad&apos;s databases</h2>
        <InfoTip text={`What nomad keeps at each site, read every few hours: size, growth a day over the last ${data.days} days, the free space inside (nomad db vacuum gives it back) and on its disk, and how long until that disk is full at the database's own growth. Staff only.`} />
      </div>
      {tidy.length > 0 && (
        <p className="text-xs text-amber-500">
          {tidy.length} old cop{tidy.length === 1 ? 'y' : 'ies'} or empty database{tidy.length === 1 ? '' : 's'}: <code>nomad db tidy</code> at the site removes each one the live database holds.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="py-1 pr-3 font-normal">Site</th>
              <th className="py-1 pr-3 font-normal">Database</th>
              <th className="py-1 pr-3 font-normal text-right">Size</th>
              <th className="py-1 pr-3 font-normal text-right">A day</th>
              <th className="py-1 pr-3 font-normal text-right">Free inside</th>
              <th className="py-1 pr-3 font-normal text-right">Disk free</th>
              <th className="py-1 pr-3 font-normal text-right">Disk full in</th>
            </tr>
          </thead>
          <tbody>
            {dbs.map((d) => (
              <tr key={`${d.site}|${d.path}`} className="border-t border-border align-top">
                <td className="py-1.5 pr-3 font-mono">{d.site || '—'}</td>
                <td className="py-1.5 pr-3">
                  <span className="font-mono" title={d.path}>{d.name}</span>
                  <span className={cn('ml-2 text-xs', (d.role === 'old copy' || d.role === 'empty') ? 'text-amber-500' : 'text-muted-foreground')}>{ROLE[d.role] || d.role}</span>
                  {d.busiest_tables?.length > 0 && (
                    <div className="text-xs text-muted-foreground">
                      most rows a day: {d.busiest_tables.map((t) => `${t.name} ${t.rows_per_day.toLocaleString()}`).join(', ')}
                    </div>
                  )}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{fmtBytes(d.bytes)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{d.grows_per_day == null ? '—' : fmtBytes(d.grows_per_day)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{fmtBytes(d.free_bytes)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{fmtBytes(d.disk_free)}</td>
                <td className={cn('py-1.5 pr-3 text-right tabular-nums', d.full_in_days != null && d.full_in_days < 90 && 'text-red-400')}>{fullIn(d.full_in_days)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

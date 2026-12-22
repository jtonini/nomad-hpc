import { MachineName, MachineNote } from '@/components/common/MachineName'
import { Fragment, useEffect, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Link, useSearchParams } from 'react-router-dom'
import { NodeDetail } from '@/components/NodeDetail'
import { LabMembers } from '@/components/LabMembers'
import { LabCheckAdmin } from '@/components/LabCheckAdmin'
import { PiNames } from '@/components/PiNames'
import { LabAccountsAdmin } from '@/components/LabAccountsAdmin'
import { LabShare } from '@/components/LabShare'
import { BackupNights, LabCleanup, LabCopies, LabNasCopies, LabStorage, ServerSpace, StaffCopies } from '@/components/StorageUse'
import { ColdData } from '@/components/ColdData'
import { FilesystemHistory } from '@/components/FilesystemHistory'
import { useApi } from '@/hooks/useApi'
import { StatCard } from '@/components/common/StatCard'
import { ProgressBar } from '@/components/common/ProgressBar'
import {
  Stethoscope, Network, HardDrive, Server, Monitor, Loader2, AlertTriangle,
  CheckCircle2, XCircle, ChevronRight, ChevronDown, ArrowRight, FlaskConical, Lock, Users, PieChart,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { machineLine } from '@/lib/workstations'
import { isStaff, startPiView } from '@/lib/session'
import { InfoTip } from '@/components/common/InfoTip'
import { diskColour, fmtBytes } from '@/lib/disks'
import { InlineDetail, LOADING, usePickedRow, useRevealOnLoad, useWide } from '@/hooks/useWide'
import { ScrollBox } from '@/components/common/ScrollBox'

const SEVERITY_COLORS = {
  high: 'text-red-400 bg-red-500/10 border-red-500/30',
  HIGH: 'text-red-400 bg-red-500/10 border-red-500/30',
  medium: 'text-amber-400 bg-amber-500/10 border-amber-500/30',
  MEDIUM: 'text-amber-400 bg-amber-500/10 border-amber-500/30',
  low: 'text-blue-400 bg-blue-500/10 border-blue-500/30',
  LOW: 'text-blue-400 bg-blue-500/10 border-blue-500/30',
}

function CausesList({ causes }) {
  if (!causes || causes.length === 0) return null
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold">Potential causes</h4>
      {causes.map((c, i) => {
        const sev = c.severity || c.confidence || 'low'
        const title = c.issue || c.cause || 'Unknown'
        return (
          <div key={i} className={cn('rounded-md border px-3 py-2', SEVERITY_COLORS[sev] || SEVERITY_COLORS.low)}>
            <div className="text-sm font-medium">[{sev.toUpperCase()}] {title}</div>
            <div className="text-xs mt-0.5 opacity-80">{c.detail}</div>
          </div>
        )
      })}
    </div>
  )
}

// Who is on a workstation at its latest per-user reading. A PI sees their
// lab's people by name and anyone else as a count.
// The machine's own disks at its latest mount reading (/, /home, a data
// disk): what the Disk card above is for / alone.
function LocalDisks({ l }) {
  const disks = l?.disks || []
  if (!disks.length) return null
  const age = l.age_hours
  return (
    <div className="space-y-1.5">
      <h4 className="text-sm font-semibold flex items-center gap-1.5">
        Local disks
        {l.stale && (
          <span className="font-normal text-amber-400">
            last reading {age < 48 ? `${Math.round(age)} h` : `${Math.round(age / 24)} days`} ago
          </span>
        )}
        <InfoTip label="What local disks shows">
          Each filesystem on this machine's own drives, as df shows it: used of what can be
          used, and what is free. Lab storage and other folders on a server are under the
          Storage tab, and a drive someone plugged in is left out. Amber from 80% full, red
          from 95%, nomad's disk alert levels; grey when the reading is old.
        </InfoTip>
      </h4>
      <div className="grid gap-2 sm:grid-cols-2">
        {disks.map((d) => (
          <div key={d.mount} className="rounded-md border border-border p-2.5">
            <div className="flex items-baseline justify-between gap-2 text-xs">
              <span className="font-mono truncate" title={[d.mount, ...(d.also || [])].join(', ')}>
                {d.mount}
                {d.also?.length > 0 && <span className="text-muted-foreground"> (also {d.also.join(', ')})</span>}
              </span>
              <span className="text-muted-foreground whitespace-nowrap">
                {d.used_percent ?? '?'}% of {fmtBytes(d.total_bytes)}
              </span>
            </div>
            <div className="mt-1.5 h-1.5 rounded-full bg-muted/40 overflow-hidden">
              <div className={cn('h-full', diskColour(d, l.stale))}
                   style={{ width: `${Math.min(100, d.used_percent ?? 0)}%` }} />
            </div>
            <div className="mt-1 text-xs text-muted-foreground">
              {fmtBytes(d.available_bytes)} free{d.fstype ? ` · ${d.fstype}` : ''}
              {d.system_disk && ' · the system disk'}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function UsersNow({ u }) {
  if (!u?.available) return null
  const people = u.people || []
  const old = u.age_hours != null && u.age_hours > 2
  const at = old
    ? <span className="text-amber-400">last reading {u.age_hours < 48 ? `${Math.round(u.age_hours)} h` : `${Math.round(u.age_hours / 24)} days`} ago</span>
    : <span>as of {new Date(String(u.as_of).replace(' ', 'T')).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</span>
  const gib = (b) => (b == null ? null : `${(b / 2 ** 30).toFixed(1)} GB`)
  return (
    <div className="space-y-1.5">
      <h4 className="text-sm font-semibold flex items-center gap-1.5">
        {old ? 'On it at the last reading' : 'On it now'}
        <span className="font-normal text-muted-foreground">{people.length + (u.others || 0)} · {at}</span>
        <InfoTip label="Who counts as on it">
          People with processes on the machine at the last per-person reading: signed in, on a
          remote desktop, or with something left running after they left. Logins, above,
          counts only those signed in. Beside each name, the memory their processes held.
          System accounts are left out.
        </InfoTip>
      </h4>
      {!people.length && !u.others ? (
        <p className="text-xs text-muted-foreground">Nobody.</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {people.map((p) => (
            <Link key={p.username} to={`/edu/trajectory?user=${encodeURIComponent(p.username)}`}
                  className="rounded-full border border-border px-2 py-0.5 text-xs hover:border-brand-500">
              {p.username}{gib(p.memory_bytes) && <span className="text-muted-foreground"> · {gib(p.memory_bytes)}</span>}
            </Link>
          ))}
          {u.others > 0 && (
            <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
              {u.others} from outside your lab
            </span>
          )}
        </div>
      )}
    </div>
  )
}

function RecommendationsList({ recommendations }) {
  if (!recommendations || recommendations.length === 0) return null
  return (
    <div className="space-y-1.5">
      <h4 className="text-sm font-semibold">Recommendations</h4>
      {recommendations.map((r, i) => (
        <div key={i} className="flex items-start gap-2 text-sm text-muted-foreground">
          <ArrowRight className="h-3.5 w-3.5 text-brand-400 shrink-0 mt-0.5" />
          <span>{r}</span>
        </div>
      ))}
    </div>
  )
}

function DiagPanel({ diag }) {
  if (!diag) return null
  // The status is the one stored with the last reading; when that reading
  // is old, say so rather than repeat it (the same hours as the list).
  const age = diag.age_hours
  const stale = age != null && age > 2
  const stopped = age != null && age > 168
  return (
    <div className="space-y-4">
      {/* Status header */}
      <div className="flex items-center justify-between">
        <div>
          {stale ? (
            <span className={cn('text-xs font-medium px-2 py-0.5 rounded-full',
              stopped ? 'bg-red-500/20 text-red-400' : 'bg-amber-500/20 text-amber-400')}>
              {stopped ? 'stopped reporting' : `no reading for ${Math.round(age)} h`}
            </span>
          ) : (
          <span className={cn('text-xs font-medium px-2 py-0.5 rounded-full',
            diag.current_status === 'healthy' || diag.current_status === 'online' ? 'bg-emerald-500/20 text-emerald-400' :
            diag.current_status === 'degraded' ? 'bg-amber-500/20 text-amber-400' : 'bg-red-500/20 text-red-400'
          )}>
            {diag.current_status}
          </span>
          )}
        </div>
        {diag.last_seen && (
          <span className="text-xs text-muted-foreground">Last seen: {new Date(diag.last_seen).toLocaleString()}</span>
        )}
      </div>

      {/* Metrics — varies by type */}
      {diag.latency_avg_ms != null && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="rounded-md border border-border p-3">
            <div className="text-xs text-muted-foreground">Latency</div>
            <div className="text-lg font-semibold">{diag.latency_avg_ms?.toFixed(1)}ms</div>
            <div className="text-xs text-muted-foreground">jitter: {diag.latency_jitter_ms?.toFixed(1)}ms</div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="text-xs text-muted-foreground">Throughput</div>
            <div className="text-lg font-semibold">{diag.throughput_mbps?.toFixed(0)} Mbps</div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="text-xs text-muted-foreground">Packet Loss</div>
            <div className="text-lg font-semibold">{diag.packet_loss_pct?.toFixed(1)}%</div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="text-xs text-muted-foreground">TCP Retrans</div>
            <div className="text-lg font-semibold">{diag.tcp_retrans}</div>
          </div>
        </div>
      )}

      {diag.usage_percent != null && (
        <div className="space-y-3">
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            Space used
            <InfoTip label="What space used means">
              How full the server's storage is at its last reading, all its pools together.
            </InfoTip>
          </div>
          <ProgressBar
            value={diag.usage_percent}
            label={`${fmtBytes(diag.used_bytes)} / ${fmtBytes(diag.total_bytes)}`}
            color={diag.usage_percent > 90 ? 'bg-red-500' : diag.usage_percent > 75 ? 'bg-amber-500' : 'bg-brand-500'}
          />
          {diag.nfs_clients > 0 && (
            <div className="flex items-center gap-1 text-sm text-muted-foreground">
              NFS clients: {diag.nfs_clients}
              <InfoTip label="What NFS clients means">
                Network connections to the server's file-sharing port (NFS) open at the last
                reading: roughly how many machines have its folders mounted and in use.
              </InfoTip>
            </div>
          )}
        </div>
      )}

      {diag.cpu_load != null && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="rounded-md border border-border p-3">
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              CPU Load
              <InfoTip label="What CPU load means">
                The load average over the last minute: about how many programs were running or
                waiting for a core. Up to the machine's number of cores it keeps up; above that,
                work waits its turn.
              </InfoTip>
            </div>
            <div className="text-lg font-semibold">
              {diag.cpu_load?.toFixed(2)}
              {diag.cpu_count > 0 && <span className="ml-1 text-xs font-normal text-muted-foreground">of {diag.cpu_count} cores</span>}
            </div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              Memory
              <InfoTip label="What memory means">
                The share of the machine's memory (RAM) programs are using. Memory the system
                borrows to cache files is not counted: it is handed back when programs need it.
              </InfoTip>
            </div>
            <div className="text-lg font-semibold">{diag.memory_used_pct?.toFixed(1)}%</div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              Disk
              <InfoTip label="What disk means">
                How full the filesystem mounted at / is on this machine. Folders on another disk
                or on a server, such as lab storage, are not part of it.
              </InfoTip>
            </div>
            <div className="text-lg font-semibold">{diag.disk_used_pct?.toFixed(1)}%</div>
          </div>
          <div className="rounded-md border border-border p-3">
            <div className="flex items-center gap-1 text-xs text-muted-foreground">
              Logins
              <InfoTip label="What logins means">
                People signed in at the last reading (at the screen or by ssh, as the system's
                own list of logins shows them), each counted once. Someone who left a program running and signed out
                isn't counted here, but is under "On it now".
              </InfoTip>
            </div>
            <div className="text-lg font-semibold">{diag.users_logged_in}</div>
          </div>
        </div>
      )}

      {diag.users_now?.available && <UsersNow u={diag.users_now} />}
      {diag.local_disks?.available && <LocalDisks l={diag.local_disks} />}
      <CausesList causes={diag.potential_causes} />
      <RecommendationsList recommendations={diag.recommendations} />
    </div>
  )
}

/* The row picked in a tab's list opens its details under it (fixes 122, 124
   and 125, as Jobs since fix 118): usePickedRow, in hooks/useWide since fix
   150 (the Cloud Analytics page uses it too). */

/* ── Tab: Network ── */
// A path's details open under its row on every screen (fix 125; before,
// from 1024 px, in a panel beside the list).
function NetworkTab() {
  const [selected, setSelected] = useState(null)
  const wide = useWide()
  const { data: paths, loading: pathsLoading } = useApi('/diagnostics/network/paths')
  const detail = useApi(selected ? `/diagnostics/network?source=${selected.source_host}&dest=${selected.dest_host}` : null, { enabled: !!selected })
  const isOn = (p) => selected?.source_host === p.source_host && selected?.dest_host === p.dest_host
  const [selRef, ask] = useRevealOnLoad(detail.loading ? LOADING : (detail.data ?? detail.error ?? null), false)
  const follow = usePickedRow(wide, detail.loading, ask)
  // Clicking the open one again closes it.
  const pick = (p, e) => {
    if (isOn(p)) { setSelected(null); return }
    follow(e)
    setSelected(p)
  }
  const body = !selected ? null :
    detail.loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto my-8" /> :
    detail.data?.diag ? <DiagPanel diag={detail.data.diag} /> :
    <p className="text-sm text-muted-foreground text-center py-8">{detail.data?.error || 'No data'}</p>
  const list = paths?.paths || []

  return (
    <div className="rounded-lg border border-border bg-card overflow-hidden">
      <div className="px-4 py-3 border-b border-border bg-muted/50 text-sm font-medium">Network paths</div>
      {pathsLoading ? (
        <div className="p-4 text-muted-foreground text-sm"><Loader2 className="h-4 w-4 animate-spin inline mr-2" />Loading...</div>
      ) : paths?.not_monitored ? (
        <p className="p-4 text-sm text-muted-foreground">{paths.reason}</p>
      ) : !list.length ? (
        <p className="p-4 text-sm text-muted-foreground">No network path has been measured yet.</p>
      ) : (
        <div className="divide-y divide-border">
          {list.map((p, i) => (
            <Fragment key={i}>
            <button ref={isOn(p) ? selRef : undefined} onClick={(e) => pick(p, e)} aria-expanded={isOn(p)} className={cn(
              'w-full text-left px-4 py-3 transition-colors scroll-mt-2',
              isOn(p) ? 'bg-brand-500/10' : 'hover:bg-muted/30'
            )}>
              <div className="text-sm font-medium">
                {p.source_name || p.source_host}
                {p.source_name && <span className="font-normal text-muted-foreground"> ({p.source_host})</span>}
                {' → '}
                {p.dest_name || p.dest_host}
                {p.dest_name && <span className="font-normal text-muted-foreground"> ({p.dest_host})</span>}
              </div>
              <div className="text-xs text-muted-foreground">{p.path_type}</div>
            </button>
            {isOn(p) && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
            </Fragment>
          ))}
        </div>
      )}
    </div>
  )
}

/* ── Tab: Storage ── */
// A server's or a filesystem's details open under its row on every screen
// (fix 124, as Workstations since fix 122; before, from 1024 px, in a panel
// beside the list).
function StorageTab({ lab = false }) {
  // ?tab=storage&server=fs1&path=/home opens that server and path (the
  // Dashboard's storage rows link here, fix 51); ?tab=storage&site=s1&fs=/home
  // one filesystem's history (fix 53: a machine's own disks, which
  // nomad-storage.sh doesn't read).
  const [params] = useSearchParams()
  const want = params.get('tab') === 'storage' ? params.get('server') : null
  const wantPath = want ? params.get('path') : null
  const wantFs = !lab && params.get('tab') === 'storage' && !want ? params.get('fs') : null
  const [selected, setSelected] = useState(want)
  const [fsSel, setFsSel] = useState(wantFs ? { site: params.get('site'), path: wantFs } : null)
  const [openPath, setOpenPath] = useState(null)
  const wide = useWide()
  const { data: devices, loading } = useApi('/diagnostics/storage')
  // Every filesystem the sites measure (staff's Diagnostics, not My Lab).
  const { data: fsList } = useApi(lab ? null : '/dashboard/filesystems', { enabled: !lab })
  const filesystems = fsList?.filesystems || []
  const isFs = (f) => fsSel && fsSel.path === f.path && (fsSel.site || null) === (f.site || null)
  // Who holds each server's space (fix 49): the servers nomad-storage.sh
  // runs on, matched to the devices by name; those the storage collector
  // doesn't read are listed too.
  const { data: use } = useApi('/diagnostics/storage-use/servers')
  const useServers = use?.servers || []
  const known = new Set((devices?.devices || []).flatMap((d) => [d.hostname, d.name].filter(Boolean)))
  const useOnly = useServers.filter((s) => !known.has(s.server))
  const listed = [...(devices?.devices || []),
    ...useOnly.map((s) => ({ hostname: s.server, storage_type: 'who holds the space', useOnly: true }))]
  // A server the storage collector knows by another name than its hostname.
  const byName = want && !listed.some((d) => d.hostname === want) && listed.find((d) => d.name === want)
  useEffect(() => {
    if (byName && selected === want) setSelected(byName.hostname)
  }, [byName, selected, want])
  const device = listed.find((d) => d.hostname === selected)
  const space = device && useServers.find((s) => s.server === device.hostname || s.server === device.name)
  const detail = useApi(selected && !device?.useOnly ? `/diagnostics/storage?hostname=${selected}` : null,
                        { enabled: !!selected && !device?.useOnly })
  const [selRef, ask] = useRevealOnLoad(fsSel ? `fs:${fsSel.site}:${fsSel.path}` : device?.useOnly ? (space ?? null)
    : (detail.loading ? LOADING : (detail.data ?? detail.error ?? null)), false, !!want || !!wantFs)
  const follow = usePickedRow(wide, detail.loading, ask)
  const pick = (hostname, e) => {
    if (selected === hostname) { setSelected(null); return }
    follow(e)
    setFsSel(null)
    setOpenPath(null)
    setSelected(hostname)
  }
  const pickFs = (f, e) => {
    if (isFs(f)) { setFsSel(null); return }
    follow(e)
    setSelected(null)
    setFsSel({ site: f.site, path: f.path })
  }
  // A filesystem nomad-storage.sh reads: its server's "who holds the space".
  const fsRow = fsSel && filesystems.find(isFs)
  const fsServer = fsRow?.space && listed.find((d) => d.hostname === fsRow.space.server || d.name === fsRow.space.server)
  // From a filesystem's details to its server's, opened under the server's row.
  const openServer = () => {
    ask()
    setFsSel(null)
    setOpenPath(fsRow.space.path)
    setSelected(fsServer.hostname)
  }
  const health = !selected || device?.useOnly ? null :
    detail.loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto my-8" /> :
    detail.data?.diag ? <DiagPanel diag={detail.data.diag} /> :
    <p className="text-sm text-muted-foreground text-center py-8">{detail.data?.error || 'No data'}</p>
  const body = fsSel ? (
    <FilesystemHistory key={`${fsSel.site}:${fsSel.path}`} site={fsSel.site} path={fsSel.path}
      note={fsRow?.space ? (fsServer ? (
        <>Who holds the space: <button onClick={openServer} className="text-brand-400 hover:underline font-mono">
          {fsRow.space.server}:{fsRow.space.path}</button> (nomad-storage.sh reads it there).</>
      ) : `Who holds the space: ${fsRow.space.server}:${fsRow.space.path}, read by nomad-storage.sh.`) : undefined} />
  ) : !selected ? null : (
    <div className="space-y-6">
      {health}
      {space && <ServerSpace key={space.server} server={space}
                             initialPath={want && (space.server === want || device?.name === want) ? wantPath : openPath} />}
    </div>
  )

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-border bg-card overflow-hidden">
        <div className="px-4 py-3 border-b border-border bg-muted/50 text-sm font-medium">Storage devices</div>
        {loading ? <div className="p-4"><Loader2 className="h-4 w-4 animate-spin" /></div> : (
          <div className="divide-y divide-border">
            {devices?.not_monitored && !useOnly.length && (
              <p className="px-4 py-4 text-sm text-muted-foreground">{devices.reason}</p>
            )}
            {!devices?.not_monitored && !listed.length && !filesystems.length && (
              <p className="px-4 py-4 text-sm text-muted-foreground">
                {lab
                  ? 'NØMAÐ watches none of your lab’s storage yet. Research computing staff can add it.'
                  : 'No storage server has reported to NØMAÐ yet.'}
              </p>
            )}
            {listed.map((d) => (
              <Fragment key={d.hostname}>
              <button ref={selected === d.hostname ? selRef : undefined} onClick={(e) => pick(d.hostname, e)} aria-expanded={selected === d.hostname} className={cn(
                'w-full text-left px-4 py-3 transition-colors scroll-mt-2',
                selected === d.hostname ? 'bg-brand-500/10' : 'hover:bg-muted/30'
              )}>
                <div className="text-sm font-medium">
                  <MachineName name={d.hostname} also={[d.name]} shown={d.name || d.hostname} />
                  {d.name && <span className="font-normal text-muted-foreground"> ({d.hostname})</span>}
                </div>
                <MachineNote name={d.hostname} also={[d.name]} />
                <div className="text-xs text-muted-foreground">{d.storage_type}</div>
              </button>
              {selected === d.hostname && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
              </Fragment>
            ))}
            {filesystems.length > 0 && (
              <details open={!!wantFs} className="group">
                <summary className="flex items-center justify-between gap-2 px-4 py-2.5 cursor-pointer list-none bg-muted/30 text-xs text-muted-foreground hover:text-foreground">
                  <span>Filesystems, day by day ({filesystems.length})</span>
                  <ChevronDown className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
                </summary>
                <div className="divide-y divide-border">
                  {filesystems.map((f) => (
                    <Fragment key={`${f.site}:${f.path}`}>
                    <button ref={isFs(f) ? selRef : undefined} onClick={(e) => pickFs(f, e)}
                            aria-expanded={!!isFs(f)} className={cn(
                      'w-full text-left px-4 py-2.5 transition-colors scroll-mt-2',
                      isFs(f) ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                    )}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-mono truncate">
                          {f.path}<span className="text-muted-foreground"> · {f.site || 'unknown site'}</span>
                        </span>
                        <span className={cn('text-xs tabular-nums', f.stale ? 'text-muted-foreground'
                          : f.used_percent >= 95 ? 'text-red-400' : f.used_percent >= 80 ? 'text-amber-400' : 'text-muted-foreground')}>
                          {f.used_percent == null ? '—' : `${Number(f.used_percent).toFixed(0)}%`}
                        </span>
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {f.space ? `df readings · who holds the space on ${f.space.server}` : 'df readings only'}
                      </div>
                    </button>
                    {isFs(f) && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
                    </Fragment>
                  ))}
                </div>
              </details>
            )}
            {wantFs && fsSel && !filesystems.some(isFs) && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
          </div>
        )}
      </div>
      {/* Data unchanged for a year (fix 109): staff's, not a PI's My lab. */}
      {!lab && isStaff() && <ColdData />}
    </div>
  )
}

/* ── Tab: Workstations ── */
// A machine's details open under its row on every screen (fix 122, as Jobs
// since fix 118; before, from 1024 px, in a panel beside the list). lab: a
// PI's My lab > Workstations.
function WorkstationTab({ labels = {}, lab = false }) {
  // ?tab=workstations&site=s1 shows one site's machines; &host=ws1 opens
  // one (fix 53: from Infrastructure, Sites and Alerts).
  const [params, setParams] = useSearchParams()
  const onTab = params.get('tab') === 'workstations'
  const siteOnly = onTab ? params.get('site') : null
  const wantHost = onTab ? params.get('host') : null
  const [selected, setSelected] = useState(wantHost)
  // Which row is highlighted: two sites can each have a "localhost".
  const [picked, setPicked] = useState(wantHost && siteOnly ? `${siteOnly}:${wantHost}` : null)
  const wide = useWide()
  const { data: wsList, loading } = useApi('/diagnostics/workstation')
  const detail = useApi(selected ? `/diagnostics/workstation?hostname=${encodeURIComponent(selected)}` : null, { enabled: !!selected })
  const [selRef, ask] = useRevealOnLoad(detail.loading ? LOADING : (detail.data ?? detail.error ?? null), false, !!wantHost)
  const follow = usePickedRow(wide, detail.loading, ask)
  // Opened by name without its site: highlight the first machine of that name.
  useEffect(() => {
    if (!wantHost || picked || !wsList?.workstations) return
    const ws = wsList.workstations.find((w) => w.hostname === wantHost)
    if (ws) setPicked(`${ws.site}:${ws.hostname}`)
  }, [wantHost, picked, wsList])
  const showAll = () => {
    const next = new URLSearchParams(params)
    next.delete('site'); next.delete('host')
    setParams(next, { replace: true })
  }
  const pick = (ws, e) => {
    const k = `${ws.site}:${ws.hostname}`
    if (picked === k) { setSelected(null); setPicked(null); return }
    follow(e)
    setSelected(ws.hostname)
    setPicked(k)
  }
  const body = !selected ? <p className="text-sm text-muted-foreground text-center py-8">Select a workstation</p> :
    detail.loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto my-8" /> :
    detail.data?.diag ? <DiagPanel diag={detail.data.diag} /> :
    <p className="text-sm text-muted-foreground text-center py-8">{detail.data?.error || 'No data'}</p>

  // Group by department. Machines whose site stopped sending readings (a
  // collector turned off months ago) go in a group of their own at the end,
  // with the date of their last reading, not the status they had then.
  const stoppedAfter = wsList?.stopped_hours ?? 168
  const lateAfter = wsList?.late_hours ?? 2
  const departments = {}
  const stopped = []
  const all = wsList?.workstations || []
  const listed = siteOnly ? all.filter((ws) => ws.site === siteOnly) : all
  for (const ws of listed) {
    if (ws.age_hours != null && ws.age_hours > stoppedAfter) { stopped.push(ws); continue }
    const dept = ws.department || 'Unknown'
    if (!departments[dept]) departments[dept] = []
    departments[dept].push(ws)
  }
  if (stopped.length) departments['\u0000stopped'] = stopped
  const groupLabel = (dept) => dept === '\u0000stopped' ? 'Stopped reporting' : (labels[dept] || dept)
  // "localhost" is how a site's own collector names the machine it runs on.
  const machineName = (ws) =>
    ['localhost', '127.0.0.1'].includes(ws.hostname) && ws.site ? `${ws.site} (localhost)` : ws.hostname
  const badge = (ws) => {
    if (ws.age_hours != null && ws.age_hours > stoppedAfter) {
      return { text: `last ${new Date(String(ws.last_seen).replace(' ', 'T')).toLocaleDateString()}`, cls: 'bg-muted text-muted-foreground' }
    }
    if (ws.age_hours != null && ws.age_hours > lateAfter) {
      return { text: `no reading for ${Math.round(ws.age_hours)} h`, cls: 'bg-amber-500/20 text-amber-400' }
    }
    // Online is the usual: a dot and the word, quiet (the page rules); the
    // others stand out.
    return {
      text: ws.status,
      quiet: ws.status === 'online',
      cls: ws.status === 'online' ? 'text-muted-foreground'
        : ws.status === 'degraded' ? 'bg-amber-500/20 text-amber-400' : 'bg-red-500/20 text-red-400',
    }
  }
  // The header's one line: how many, and how many are not online.
  const notOnline = listed.filter((ws) => !(ws.age_hours != null && ws.age_hours > stoppedAfter) && ws.status !== 'online')
  const countOf = (st) => notOnline.filter((ws) => ws.status === st).length
  const summary = [`${listed.length} ${listed.length === 1 ? 'workstation' : 'workstations'}`,
    ...['offline', 'degraded'].filter((st) => countOf(st)).map((st) => `${countOf(st)} ${st}`),
    ...(stopped.length ? [`${stopped.length} stopped reporting`] : [])].join(' · ')

  return (
    <div>
      <div className="rounded-lg border border-border bg-card overflow-hidden">
        <div className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3 border-b border-border bg-muted/50">
          <span className="text-sm font-medium">Workstations</span>
          {listed.length > 0 && <span className="text-xs text-muted-foreground">{summary}</span>}
        </div>
        {!loading && !all.length && (
          <p className="p-4 text-sm text-muted-foreground">
            {lab
              ? 'NØMAÐ watches none of your lab’s workstations yet. Research computing staff can add them.'
              : 'No workstation has reported to NØMAÐ yet.'}
          </p>
        )}
        {siteOnly && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 border-b border-border text-xs">
            <span>Only <span className="font-mono">{siteOnly}</span>'s machines ({listed.length} of {all.length})</span>
            <button onClick={showAll} className="text-brand-400 hover:underline">Show all</button>
          </div>
        )}
        {!loading && siteOnly && !listed.length && (
          <p className="p-4 text-sm text-muted-foreground">No workstation reports from this site.</p>
        )}
        {loading ? <div className="p-4"><Loader2 className="h-4 w-4 animate-spin" /></div> : (
          <ScrollBox label="Workstations" rows={14} rowRem={2.6} open={!!picked} className="rounded-none" noteClassName="mt-0 border-t border-border px-4 py-2">
            {Object.entries(departments).map(([dept, machines]) => (
              <div key={dept}>
                <div className="px-4 py-2 text-xs font-medium text-muted-foreground bg-muted/30">{groupLabel(dept)} ({machines.length})</div>
                <div className="divide-y divide-border">
                  {machines.map((ws) => (
                    <Fragment key={`${ws.site}:${ws.hostname}`}>
                    <button ref={picked === `${ws.site}:${ws.hostname}` ? selRef : undefined} onClick={(e) => pick(ws, e)} aria-expanded={picked === `${ws.site}:${ws.hostname}`} className={cn(
                      'w-full text-left px-4 py-2.5 transition-colors scroll-mt-2',
                      picked === `${ws.site}:${ws.hostname}` ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                    )}>
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <MachineName name={ws.hostname} shown={machineName(ws)} under
                                       className="min-w-0 text-sm font-medium" labelClassName="block truncate" />
                          {machineLine(ws, lateAfter) && (
                            <div className="text-xs text-muted-foreground">{machineLine(ws, lateAfter)}</div>
                          )}
                        </div>
                        <span className={cn('inline-flex items-center gap-1.5 text-xs px-1.5 py-0.5 rounded-full whitespace-nowrap', badge(ws).cls)}>
                          {badge(ws).quiet && <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />}
                          {badge(ws).text}
                        </span>
                      </div>
                    </button>
                    {picked === `${ws.site}:${ws.hostname}` && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
                    </Fragment>
                  ))}
                </div>
              </div>
            ))}
          </ScrollBox>
        )}
      </div>
    </div>
  )
}

/* ── Tab: Nodes ── */
// A node's details open under its row on every screen (fix 125; before,
// from 1024 px, in a panel beside the list).
function NodesTab() {
  // A node is identified by its cluster as well as its name: two clusters can
  // both have a "node01", and the detail must be asked about the right one.
  const [params] = useSearchParams()
  const [selected, setSelected] = useState(
    params.get('node') ? { hostname: params.get('node'), cluster: params.get('cluster') } : null)
  const wide = useWide()
  const { data: nodeList, loading } = useApi('/diagnostics/nodes')
  const detail = useApi(
    selected ? `/diagnostics/nodes?node_name=${encodeURIComponent(selected.hostname)}`
      + (selected.cluster ? `&cluster=${encodeURIComponent(selected.cluster)}` : '') : null,
    { enabled: !!selected })
  // Opened from the Nodes page (?node=): on a phone, scrolled to once shown.
  const [selRef, ask] = useRevealOnLoad(detail.loading ? LOADING : (detail.data ?? detail.error ?? null), false, !!params.get('node'))
  const follow = usePickedRow(wide, detail.loading, ask)

  const nodes = nodeList?.nodes || []
  const clusters = nodes.reduce((acc, n) => {
    const name = n.cluster || n.source_site || 'unknown'
    ;(acc[name] ||= []).push(n)
    return acc
  }, {})
  const isSelected = (n) => selected && selected.hostname === n.hostname && selected.cluster === n.cluster
  const pick = (n, e) => {
    if (isSelected(n)) { setSelected(null); return }
    follow(e)
    setSelected({ hostname: n.hostname, cluster: n.cluster })
  }
  const body = !selected ? null :
    detail.loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto my-8" /> :
    detail.data?.diag ? <NodeDetail diag={detail.data.diag} /> :
    <p className="text-sm text-muted-foreground text-center py-8">{detail.data?.error || 'No data'}</p>

  return (
    <div className="rounded-lg border border-border bg-card overflow-hidden">
      <div className="px-4 py-3 border-b border-border bg-muted/50 text-sm font-medium">Nodes</div>
      {loading ? <div className="p-4"><Loader2 className="h-4 w-4 animate-spin" /></div> : nodeList?.not_monitored ? (
        <p className="p-4 text-sm text-muted-foreground">{nodeList.reason}</p>
      ) : !nodes.length ? (
        <p className="p-4 text-sm text-muted-foreground">No node has reported to NØMAÐ yet.</p>
      ) : (
        <ScrollBox label="Nodes" rows={12} rowRem={3.5} open={!!selected} className="rounded-none" noteClassName="mt-0 border-t border-border px-4 py-2">
          {Object.entries(clusters).sort(([a], [b]) => a.localeCompare(b)).map(([name, members]) => {
            const unhealthy = members.filter((n) => !n.is_healthy).length
            return (
              <div key={name}>
                <div className="flex items-baseline justify-between px-4 py-2 border-b border-border bg-muted/30">
                  <span className="text-sm font-semibold">{name}</span>
                  <span className="text-xs text-muted-foreground">
                    {members.length} node{members.length === 1 ? '' : 's'}
                    {unhealthy > 0 && <span className="text-amber-400"> · {unhealthy} not healthy</span>}
                  </span>
                </div>
                <div className="divide-y divide-border">
                  {members.map((n) => (
                    <Fragment key={`${name}/${n.hostname}`}>
                    <button ref={isSelected(n) ? selRef : undefined} onClick={(e) => pick(n, e)}
                      aria-expanded={!!isSelected(n)} className={cn(
                      'w-full text-left px-4 py-2.5 transition-colors scroll-mt-2',
                      isSelected(n) ? 'bg-brand-500/10' : 'hover:bg-muted/30'
                    )}>
                      <div className="flex items-center justify-between">
                        <MachineName name={n.hostname} className="text-sm font-medium" />
                        <div className="flex items-center gap-2">
                          <span className="text-xs text-muted-foreground">{n.partition}</span>
                          {n.is_healthy ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" aria-label="healthy" /> : <XCircle className="h-3.5 w-3.5 text-amber-500" aria-label="not healthy" />}
                        </div>
                      </div>
                      {/* Allocation is what Slurm reserved, not what is in use; load is the use. */}
                      <div className="text-xs text-muted-foreground">
                        CPU allocated: {n.cpu_alloc_percent != null ? `${n.cpu_alloc_percent.toFixed(0)}%` : '\u2014'} · Memory allocated: {n.memory_alloc_percent != null ? `${n.memory_alloc_percent.toFixed(0)}%` : '\u2014'} · Load: {n.cpu_load != null ? n.cpu_load.toFixed(1) : '\u2014'}
                      </div>
                    </button>
                    {isSelected(n) && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
                    </Fragment>
                  ))}
                </div>
              </div>
            )
          })}
          {/* A node a link names that isn't in the list: its details at the end. */}
          {selected && !nodes.some(isSelected) && <InlineDetail className="max-w-5xl">{body}</InlineDetail>}
        </ScrollBox>
      )}
    </div>
  )
}

/* ── Main Page ── */
const tabs = [
  { id: 'network', label: 'Network', icon: Network },
  { id: 'storage', label: 'Storage', icon: HardDrive },
  { id: 'workstations', label: 'Workstations', icon: Monitor },
  { id: 'nodes', label: 'Nodes', icon: Server },
  // Each lab's members by NetID (fix 46): staff see every lab here.
  { id: 'labs', label: 'Labs', icon: Users },
]
// A PI's "My Lab": their lab's people, machines and storage only. The API
// holds them to it too.
const labTabs = [{ id: 'members', label: 'Members', icon: Users },
  // Its share of each cluster (fix 83).
  { id: 'clusters', label: 'Cluster use', icon: PieChart },
  ...tabs.filter((t) => t.id === 'workstations' || t.id === 'storage')]

export function DiagnosticsPage({ lab = false }) {
  const w = useWords()
  // ?tab=nodes&node=node01&cluster=clusterA opens a node (the Nodes page links
  // here); other tabs by name.
  // The tab is the address's (fix 54): the menu's items and search open a
  // tab by address, and a tab picked here is in the address, so the menu
  // shows where you are and Back goes to the tab before.
  const [params, setParams] = useSearchParams()
  const want = params.get('tab')
  const activeTab = lab ? (['members', 'clusters', 'workstations', 'storage'].includes(want) ? want : 'members')
    : (['network', 'storage', 'workstations', 'nodes', 'labs'].includes(want) ? want : 'network')
  // Another tab: the last one's own choices (a server, a node, a lab) go.
  const setActiveTab = (id) => { if (id !== activeTab) setParams({ tab: id }) }
  const { data: scope, loading: scopeLoading } = useApi('/diagnostics/scope')
  const labels = scope?.labels || {}
  const [piError, setPiError] = useState(null)

  if (lab && scopeLoading) {
    return <Loader2 className="h-4 w-4 animate-spin mx-auto my-16" />
  }
  // Staff who lead a lab themselves (a lab whose PI runs NØMAÐ, say): staff
  // see every lab under Admin; the lab as its PI sees it is one click away,
  // the user menu's My PI view (fix 67), offered here too (fix 154).
  const ownLeads = (scope?.staff && scope?.own_leads) || []
  if (lab && !(scope?.labs || []).length && ownLeads.length) {
    return (
      <div className="mx-auto mt-16 max-w-md rounded-lg border border-border bg-card p-8 text-center">
        <FlaskConical className="mx-auto h-6 w-6 text-muted-foreground" />
        <p className="mt-3 text-sm font-medium">You lead {ownLeads.join(', ')}.</p>
        <p className="mt-1 text-sm text-muted-foreground">
          As staff you see every lab under Admin. My lab is the Console as {ownLeads.length > 1 ? 'their' : 'its'} PI
          sees it: {ownLeads.length > 1 ? 'their' : 'its'} people, machines and storage. Switch to it here or from your
          name at the top; the bar at the top brings you back.
        </p>
        <button type="button" onClick={() => startPiView().catch((e) => setPiError(e.message))}
                className="mt-4 inline-flex items-center gap-2 rounded-md bg-brand-500 px-4 py-2 text-sm font-medium text-white hover:bg-brand-600">
          <FlaskConical className="h-4 w-4" aria-hidden="true" /> My PI view
        </button>
        {piError && <p className="mt-2 text-xs text-destructive" role="alert">{piError}</p>}
      </div>
    )
  }
  if (lab && !(scope?.labs || []).length) {
    // Settings that can't be read are not "no lab": say which it is.
    const unavailable = scope?.settings_unavailable
    return (
      <div className="mx-auto mt-16 max-w-md rounded-lg border border-border bg-card p-8 text-center">
        <Lock className="mx-auto h-6 w-6 text-muted-foreground" />
        <p className="mt-3 text-sm font-medium">
          {unavailable ? 'Lab pages are unavailable for the moment.' : 'This page is for the PI of a lab.'}
        </p>
        <p className="mt-1 text-sm text-muted-foreground">
          {unavailable
            ? `NØMAÐ's settings can't be read right now, so it can't tell which lab is yours. ${cap(w.staff)} see the details.`
            : "NØMAÐ doesn't know of a lab you lead. Your own jobs, how you're doing and your storage are under Me in the menu."}
        </p>
      </div>
    )
  }
  // The menu has a place for each of these (fix 57): a PI's Members,
  // Workstations and Storage are in My lab, and staff's Labs is Labs and
  // groups' first page. So the page shows its own tabs only for what the
  // menu doesn't: Diagnostics' Network, Storage, Workstations and Nodes,
  // as sections of the page under the family's tabs; and a lab's, for staff.
  // A research assistant of a lab who leads none (fix 59).
  const assistantOnly = (scope?.assists || []).length > 0 && !(scope?.led || []).length
  const labsPage = !lab && activeTab === 'labs'
  const shown = lab ? (isStaff() ? labTabs : []) : (labsPage ? [] : tabs.filter((t) => t.id !== 'labs'))
  const Icon = lab ? FlaskConical : labsPage ? Users : Stethoscope

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Icon className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">
          {lab ? (scope.labs.join(', ') || 'My Lab') : labsPage ? 'Labs' : 'Diagnostics'}
        </h1>
      </div>
      {lab && (
        <p className="text-sm text-muted-foreground -mt-3">
          {assistantOnly
            ? "As its research assistant you see the lab as its PI does: its people, its use of the clusters, workstations and storage, who ran what, how the machines are doing now, and what to look at."
            : "Your lab's people, its use of the clusters, workstations and storage: who ran what, how the machines are doing now, and what to look at."}
          {scope.people > 1 && (
            <>
              {' '}How {assistantOnly ? "the lab's" : "your lab's"} {scope.people} people are doing is under{' '}
              <Link to="/edu/trajectory" className="text-brand-500 hover:underline">How they&apos;re doing</Link>;
              {' '}their jobs under{' '}
              <Link to="/edu/explain" className="text-brand-500 hover:underline">The lab's jobs</Link>.
            </>
          )}
        </p>
      )}

      {shown.length > 0 && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Sections of this page">
          {shown.map((tab) => {
            const TabIcon = tab.icon
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                aria-pressed={activeTab === tab.id}
                className={cn(
                  'flex items-center gap-2 rounded-full border px-3 py-1 text-sm transition-colors',
                  activeTab === tab.id
                    ? 'border-brand-500/60 bg-brand-500/10 font-medium text-foreground'
                    : 'border-border text-muted-foreground hover:bg-accent hover:text-foreground'
                )}
              >
                <TabIcon className="h-4 w-4" aria-hidden="true" />
                {tab.label}
              </button>
            )
          })}
        </div>
      )}

      {!lab && activeTab === 'network' && <NetworkTab />}
      {activeTab === 'storage' && (
        <div className="space-y-6">
          {lab && <LabCleanup />}
          {lab && <LabNasCopies />}
          {lab && <LabCopies />}
          {lab && <LabStorage />}
          <StorageTab lab={lab} />
          {!lab && <BackupNights />}
          {!lab && <StaffCopies />}
        </div>
      )}
      {activeTab === 'workstations' && <WorkstationTab labels={labels} lab={lab} />}
      {!lab && activeTab === 'nodes' && <NodesTab />}
      {/* Staff's side of the lab membership check (fix 89): the term's labs, and the to-do. */}
      {!lab && activeTab === 'labs' && <LabCheckAdmin />}
      {/* PIs' names in the emails (fix 147): how each is greeted, and an administrator's change. */}
      {!lab && activeTab === 'labs' && <PiNames />}
      {/* Account requests from PIs (fix 102): open ones, and closing them. */}
      {!lab && activeTab === 'labs' && <LabAccountsAdmin />}
      {(lab ? activeTab === 'members' : activeTab === 'labs') && <LabMembers fold={!lab} />}
      {lab && activeTab === 'clusters' && <LabShare />}
    </div>
  )
}

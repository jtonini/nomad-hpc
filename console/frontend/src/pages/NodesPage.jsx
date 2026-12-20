// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useSearchParams } from 'react-router-dom'
import { useApi } from '@/hooks/useApi'
import { NODE_SORTS, isCluster, nodesView, shownNodes, viewLabel } from '@/lib/dashLinks'
import { Server, Loader2, AlertTriangle, Cpu, Zap, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { isStaff } from '@/lib/session'
import { NodeDetail } from '@/components/NodeDetail'
import { InfoTip } from '@/components/common/InfoTip'
import { diskColour, fmtBytes } from '@/lib/disks'
import { coresUse, memoryUse } from '@/lib/nodeUse'
import { MaintenanceTag, useMaintenance } from '@/components/Maintenance'

const fmtAge = (h) => (h == null ? 'a while' : h >= 48 ? `${Math.round(h / 24)} days` : h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : `${Math.round(h)}h`)

// A node's local disk, read from its head node (nomad 1.14, node_disks).
const diskTitle = (d) => `${d.path}: ${d.used_percent ?? '?'}% of ${fmtBytes(d.total_bytes)} used, `
  + `${fmtBytes(d.available_bytes)} free`
  + (d.system_disk ? ' (a folder on the node\'s system disk)' : d.mount && d.mount !== d.path ? ` (on ${d.mount})` : '')
  + (d.age_hours != null ? `; read ${fmtAge(d.age_hours)} ago` : '')

// Why a count by owner (nomad 1.14.3) didn't finish.
const STOPPED = {
  'time limit': 'it stopped at its time limit',
  'unreadable folders': 'some folders could not be read',
  'no such folder': 'the folder was not there',
  'no access': 'the collector could not enter the folder',
  'count failed': 'it failed',
  'no answer': 'the node did not finish answering',
}

// Who has the data on a node's local disk: the largest owners, staff only
// (the API sends names to staff alone).
function DiskOwners({ d }) {
  const o = d.owners
  if (!o) return null
  const share = (b) => {
    const p = d.total_bytes ? Math.round((100 * b) / d.total_bytes) : null
    return p == null ? '' : p >= 1 ? ` · ${p}% of the disk` : ' · under 1%'
  }
  return (
    <div className="mt-2 rounded-md border border-border/60 bg-muted/20 px-2.5 py-2">
      <div className="text-xs font-medium text-muted-foreground mb-1">
        Who has the data <span className="font-normal">· counted {fmtAge(o.age_hours)} ago</span>
      </div>
      {o.owners === 0 ? <p className="text-xs text-muted-foreground">Nothing in it.</p> : (
        <ul className="space-y-0.5">
          {o.top.map((u) => (
            <li key={u.user} className="flex items-baseline justify-between gap-3 text-sm">
              <span className="font-mono truncate">{u.user}</span>
              <span className="shrink-0 tabular-nums text-xs text-muted-foreground">{fmtBytes(u.bytes)}{share(u.bytes)}</span>
            </li>
          ))}
          {o.others > 0 && (
            <li className="flex items-baseline justify-between gap-3 text-xs text-muted-foreground">
              <span>{o.others} other{o.others === 1 ? '' : 's'}</span>
              <span className="shrink-0 tabular-nums">{fmtBytes(o.others_bytes)}</span>
            </li>
          )}
        </ul>
      )}
      {!o.complete && (
        <p className="mt-1 text-xs text-amber-400">
          {(o.unreadable_by || []).length > 0
            ? `Not a full count: folders of ${o.unreadable_by.join(', ')} could not be read, so their data is not counted.`
            : `Not a full count: ${STOPPED[o.stopped] || 'it did not finish'}, so the sizes may be larger.`}
        </p>
      )}
    </div>
  )
}

// A node's box: plain when idle, indigo the more of it is given to jobs; out
// of service a plain box with a coloured left edge, amber when drained on
// purpose, red when down or failing (the page rules: colour for action).
const BUCKET_STYLE = {
  idle:      'bg-card border-border',
  mixed:     'bg-brand-500/10 border-brand-400/30',
  allocated: 'bg-brand-500/20 border-brand-500/40',
  down:      'bg-card border-border border-l-4 border-l-red-500',
}
const drained = (n) => /drain/i.test(String(n.state || '')) && !/down|fail/i.test(String(n.state || ''))
const boxStyle = (n) => (n.bucket === 'down' && drained(n)
  ? 'bg-card border-border border-l-4 border-l-amber-500' : BUCKET_STYLE[n.bucket] || BUCKET_STYLE.idle)

const BUCKET_DOT = {
  idle: 'bg-emerald-500', mixed: 'bg-brand-400',
  allocated: 'bg-brand-500', down: 'bg-red-500',
}

// What the order rests on, when the box doesn't already show it (fix 53).
function sortedBy(n, sort) {
  if (sort === 'load') {
    return n.cpu_load == null ? 'load: no reading'
      : `load ${n.cpu_load}${n.load_per_cpu != null ? ` · ${n.load_per_cpu} per CPU` : ''}`
  }
  if (sort === 'gpu' && n.is_gpu) {
    return n.gpu_busy_percent == null ? 'GPU busy: no recent reading' : `GPU busy ${n.gpu_busy_percent}%`
  }
  if (sort === 'state') return n.bucket
  return null
}

// A node's timeline (fix 101).
const timelineOf = (site, node) => `/nodes/timeline?${new URLSearchParams({ site, node })}`

function NodeBox({ n, onOpen, open, pointed, boxRef, sort, to }) {
  // Everyone opens a node's panel (fix 120; before, only staff, and others its
  // timeline): its jobs, other people's as other people's for those who
  // aren't staff, and the Timeline button there.
  const Tag = onOpen ? 'button' : to ? Link : 'div'
  return (
    <Tag ref={boxRef}
      {...(onOpen ? { type: 'button', onClick: onOpen, 'aria-label': `Open ${n.name}` }
        : to ? { to, 'aria-label': `${n.name}: its timeline` } : {})}
      {...(pointed && !onOpen ? { 'aria-current': 'true', tabIndex: -1 } : {})}
      className={cn('rounded-md border p-2.5 text-left w-full scroll-mt-24', boxStyle(n),
        (onOpen || to) && 'block cursor-pointer transition hover:ring-1 hover:ring-brand-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        (open || pointed) && 'ring-2 ring-brand-500')}>
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium truncate">{n.name}</span>
        {n.is_gpu && <Zap className="h-3 w-3 text-amber-400 shrink-0" title="GPU node" />}
      </div>
      <div className="text-[12px] text-muted-foreground mt-1">
        {n.cpus_total}c · {n.memory_gb}GB
      </div>
      {sortedBy(n, sort) && <div className="text-[12px] text-foreground/80 mt-0.5 truncate">{sortedBy(n, sort)}</div>}
      <div className="mt-1.5 space-y-1">
        <Bar label="cpu" pct={n.cpu_alloc_percent} used={n.cpu_busy_percent ?? null} title={coresUse(n).title} />
        {(() => {
          // In use by programs where nomad reads the node; else held, the file cache
          // counted, drawn pale and not as the figure (fix 116).
          const m = memoryUse(n)
          return <Bar label="mem" pct={n.memory_alloc_percent} used={m.used} held={m.held} title={m.title} />
        })()}
        {(n.disks || []).map((d) => (
          <Bar key={d.path} label="disk" pct={d.used_percent == null ? null : Math.round(d.used_percent)} colour={diskColour(d)}
               title={diskTitle(d)} />
        ))}
      </div>
      {!n.healthy && n.reason && (
        <div className="text-xs text-foreground/80 mt-1 truncate" title={n.reason}>
          <span className={drained(n) ? 'text-amber-400' : 'text-red-400'}>{drained(n) ? 'drained' : 'down'}:</span> {n.reason}
        </div>
      )}
    </Tag>
  )
}

// The node's jobs, people and recent history, beside the grid: the same for
// everyone, the server naming only whom the caller may see (fix 120).
function NodePanel({ node, onClose, staff }) {
  const { data, loading } = useApi(
    `/nodes/detail?node_name=${encodeURIComponent(node.name)}&cluster=${encodeURIComponent(node.cluster)}`)
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  // In document.body: the page's own containers would otherwise hold the
  // fixed panel inside them.
  return createPortal(
    <>
    <div className="fixed inset-0 z-40 bg-black/40" onClick={onClose} aria-hidden="true" />
    <aside role="dialog" aria-label={`${node.name} on ${node.cluster}`}
           className="fixed right-0 top-0 z-50 h-full w-full max-w-xl overflow-y-auto border-l border-border bg-background p-5 shadow-2xl">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          {node.name} <span className="text-sm font-normal text-muted-foreground">on {data?.diag?.node?.source_site || node.cluster}</span>
        </h2>
        <div className="flex items-center gap-2">
          {(node.site || data?.diag?.node?.source_site) && (
            <Link to={timelineOf(node.site || data.diag.node.source_site, node.name)}
                  className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-accent">Timeline</Link>
          )}
          <button type="button" onClick={onClose} aria-label="Close"
                  className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground">
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>
      {(node.disks || []).length > 0 && (
        <div className="mb-4 rounded-lg border border-border bg-card p-3">
          <div className="text-xs font-medium text-muted-foreground mb-2">Local disk</div>
          <div className="space-y-2">
            {node.disks.map((d) => (
              <div key={d.path} className="text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono">{d.path}</span>
                  <span className={cn(d.used_percent >= 95 ? 'text-red-400' : d.used_percent >= 80 ? 'text-amber-400' : 'text-muted-foreground')}>
                    {d.used_percent ?? '?'}% of {fmtBytes(d.total_bytes)} · {fmtBytes(d.available_bytes)} free
                  </span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-muted/40 overflow-hidden">
                  <div className={cn('h-full', diskColour(d))} style={{ width: `${Math.min(100, d.used_percent ?? 0)}%` }} />
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {d.system_disk ? 'A folder on the node\'s system disk (/): a job that fills it can take the node down.'
                    : d.mount && d.mount !== d.path ? `On ${d.mount}.` : 'Its own filesystem.'}
                  {d.age_hours != null && ` Read ${fmtAge(d.age_hours)} ago${d.stale ? ' (old: the collector has not read it since).' : '.'}`}
                </div>
                <DiskOwners d={d} />
              </div>
            ))}
          </div>
        </div>
      )}
      {loading ? <Loader2 className="h-4 w-4 animate-spin mx-auto my-8" />
        : data?.diag ? <NodeDetail diag={data.diag} showDiagnosticsLink={staff} />
        : <p className="text-sm text-muted-foreground">{data?.error || 'No details for this node.'}</p>}
    </aside>
    </>,
    document.body,
  )
}

// A bar: what Slurm allocated (pct), and, when read, what is in use (used,
// fix 111): allocated pale, in use solid over it from the left.
const ALLOCATED = 'bg-brand-500/25 dark:bg-brand-500/35'
const IN_USE = 'bg-brand-600 dark:bg-brand-300'
// Held with the file cache counted (fix 116): striped grey, not the blue of in use.
const HELD = 'bg-[repeating-linear-gradient(135deg,rgba(148,163,184,0.45)_0_3px,transparent_3px_6px)]'

// What the two tones mean, in words beside them (not by colour alone).
function UseLegend({ held = false }) {
  const swatch = (c) => <span className={cn('inline-block h-1.5 w-4 rounded-full align-middle', c)} aria-hidden="true" />
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
      <span>{swatch(ALLOCATED)} allocated by Slurm</span>
      <span>{swatch(IN_USE)} in use</span>
      {held && <span title="Where nomad doesn't read the node's memory itself: Slurm's free memory, which counts the file cache as used">{swatch(HELD)} memory held, file cache counted</span>}
    </span>
  )
}

function Bar({ label, pct, used = null, held = null, colour = 'bg-brand-500/70', title }) {
  const inUse = used != null || held != null
  // Nothing allocated but some in use (fix 114): a Slurm that doesn't allocate memory
  // (hpc0) said "0%" beside a full bar. The figure is then what is in use; never
  // what is only held with the file cache counted (fix 116: an idle node read 82%).
  const shown = used != null && !pct && used > 0 ? used : pct
  return (
    <div className="flex items-center gap-1" title={title}>
      <span className="text-[12px] text-muted-foreground w-8">{label}</span>
      <div className={cn('relative flex-1 rounded-full bg-muted/40 overflow-hidden', inUse ? 'h-1.5' : 'h-1')}>
        <div className={cn('absolute inset-y-0 left-0', inUse ? ALLOCATED : colour)}
             style={{ width: `${Math.min(100, pct ?? 0)}%` }} />
        {held != null && <div className={cn('absolute inset-y-0 left-0', HELD)} style={{ width: `${Math.min(100, held)}%` }} />}
        {used != null && <div className={cn('absolute inset-y-0 left-0', IN_USE)} style={{ width: `${Math.min(100, used)}%` }} />}
      </div>
      <span className="text-[12px] tabular-nums text-muted-foreground w-9 text-right">{shown == null ? '?' : `${Math.round(shown)}%`}</span>
    </div>
  )
}

function ClusterSection({ c, nodes, onOpen, openNode, pointed, pointedRef, sort, maintenance }) {
  const ct = c.counts
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Server className="h-4 w-4 text-brand-500" />
          <h3 className="text-sm font-semibold font-mono">{c.cluster}</h3>
          <span className="text-xs text-muted-foreground">
            {/* Cores counted as cores, and GPUs as GPUs (fix 68): "3 GPU" read as three GPUs. */}
            {ct.total} nodes · {(c.cpus_total || 0).toLocaleString()} cores
            {c.gpu_nodes ? ` · ${c.gpu_nodes} GPU node${c.gpu_nodes === 1 ? '' : 's'}${c.gpus_total ? ` (${c.gpus_total} GPU${c.gpus_total === 1 ? '' : 's'})` : ''}` : ''}
          </span>
          {/* In declared maintenance (fix 93): said so, in grey, in place of the amber. */}
          <MaintenanceTag window={maintenance} />
          {c.stale && (
            <span className={cn('inline-flex items-center gap-1 text-xs', maintenance ? 'text-muted-foreground' : 'text-amber-400')}
                  title={`Last reported ${c.last_reported}`}>
              {!maintenance && <AlertTriangle className="h-3.5 w-3.5" />}
              {maintenance ? `last reading ${fmtAge(c.age_hours)} ago` : `stopped reporting ${fmtAge(c.age_hours)} ago`}
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          {ct.down > 0 && <span className="text-amber-400 font-medium">{ct.down} out of service</span>}
          {ct.allocated > 0 && <span>{ct.allocated} busy</span>}
          {ct.mixed > 0 && <span>{ct.mixed} mixed</span>}
          <span>{ct.idle} idle</span>
        </div>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2">
        {nodes.map((n) => {
          const here = pointed === n.name
          return (
            <NodeBox key={n.name} n={n} pointed={here} boxRef={here ? pointedRef : undefined} sort={sort}
                     open={openNode?.cluster === c.cluster && openNode?.name === n.name}
                     to={c.site ? timelineOf(c.site, n.name) : null}
                     onOpen={onOpen ? () => onOpen({ cluster: c.cluster, site: c.site, name: n.name, disks: n.disks }) : null} />
          )
        })}
      </div>
    </div>
  )
}

export function NodesPage() {
  const { data, loading, error } = useApi('/nodes/', { refreshInterval: 15000 })
  const { bySite: inMaintenance } = useMaintenance()
  const [openNode, setOpenNode] = useState(null)
  const staff = isStaff()
  // What a link asked for (the Dashboard's, fix 51): ?only=gpu|unavailable,
  // ?sort=cpu|memory, ?cluster= (as the Dashboard names it, by site), and
  // ?node=, opened (for everyone since fix 120).
  const [params, setParams] = useSearchParams()
  const view = nodesView(params)
  const pointedRef = useRef(null)
  const [pointedDone, setPointedDone] = useState(null)
  // The node in the cluster named, else wherever a node of that name is.
  const holds = (c) => c.nodes.some((n) => n.name === view.node)
  const target = view.node && data?.clusters
    ? data.clusters.find((c) => isCluster(c, view.cluster) && holds(c)) || data.clusters.find(holds) || null
    : null
  useEffect(() => {
    if (!target || pointedDone === `${target.cluster}/${view.node}`) return
    setPointedDone(`${target.cluster}/${view.node}`)
    const n = target.nodes.find((x) => x.name === view.node)
    setOpenNode({ cluster: target.cluster, site: target.site, name: n.name, disks: n.disks })
    requestAnimationFrame(() => pointedRef.current?.scrollIntoView({ block: 'center' }))
  }, [target, view.node, pointedDone])
  const close = () => {
    setOpenNode(null)
    if (params.get('node')) {
      const next = new URLSearchParams(params)
      next.delete('node')
      setParams(next, { replace: true })
    }
  }

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading nodes...</div>
  }
  if (error) {
    return <div className="flex items-center justify-center h-64 text-destructive"><AlertTriangle className="h-5 w-5 mr-2" /> {error}</div>
  }

  const { clusters: all } = data
  const named = all.filter((c) => isCluster(c, view.cluster))
  const clusters = view.cluster && !named.length ? all : named
  const sections = clusters.map((c) => ({ c, nodes: shownNodes(c.nodes, view) }))
    .filter((s) => s.nodes.length || !view.only)
  // The order is said beside the Sort by menu; the note above the grid says
  // which nodes are shown.
  const filtered = Boolean(view.only || (view.cluster && named.length))
  const order = NODE_SORTS.find((x) => x.id === (view.sort || 'name'))
  const every = all.flatMap((c) => c.nodes)
  const hasData = {
    load: every.some((n) => n.load_per_cpu != null),
    gpu: every.some((n) => n.gpu_busy_percent != null),
    disk: every.some((n) => (n.disks || []).length),
  }
  const setSort = (id) => {
    const next = new URLSearchParams(params)
    if (id === 'name') next.delete('sort')
    else next.set('sort', id)
    setParams(next, { replace: true })
  }
  const totalNodes = clusters.reduce((s, c) => s + c.counts.total, 0)
  const totalDown = clusters.reduce((s, c) => s + c.counts.down, 0)

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Cpu className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Nodes</h1>
        <span className="text-sm text-muted-foreground">
          {totalNodes} nodes across {clusters.length} cluster{clusters.length !== 1 ? 's' : ''}
          {totalDown > 0 && <span className="text-amber-400"> · {totalDown} out of service</span>}
        </span>
        <InfoTip label="What the boxes show">
          Each node as its cluster last reported it (every few minutes). Plain: idle. Indigo:
          some of its cores given to jobs, darker when all of them are. A coloured left edge:
          out of service, amber when drained, red when down or failing a health check. The bars are the share of the node's cores and memory given
          to jobs (pale), and, solid over it, how much is in use: cores busy, from the node's
          load average, and memory in use, its total less what Slurm reports free (on some
          Slurm versions the file cache counts as used). A job holds what it was given whether
          it uses it or not; hover over a bar for both figures. Where the site reads the
          nodes' local disks (nomad 1.14), a third bar shows how full each is: amber from 80%,
          red from 95%, grey when the reading is old. Sort by orders the nodes within each
          cluster: load is the node's load average (how many threads want a CPU) and GPU busy
          its GPUs' average use in the last reading (the last two hours); those two show on
          each box when chosen.
        </InfoTip>
      </div>
      <p className="text-xs text-muted-foreground -mt-3">
        {staff
          ? 'Click a node to see the jobs running on it, whose they are, the last jobs that ended there, and who has data on its local disk; click a job there for its details.'
          : 'Click a node to see the jobs running on it, as Slurm’s queue shows them, and the last jobs that ended there (yours, and your lab’s if you lead one, by name), and its timeline; click a job there for its details.'}
      </p>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
        <label htmlFor="node-sort" className="text-muted-foreground">Sort by</label>
        <select id="node-sort" value={order.id} onChange={(e) => setSort(e.target.value)}
                className="rounded-md border border-border bg-card px-2 py-2 sm:py-1 text-xs text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-500">
          {NODE_SORTS.map((x) => (
            <option key={x.id} value={x.id} disabled={hasData[x.id] === false && x.id !== order.id}>
              {x.label}{hasData[x.id] === false ? ' (no readings)' : ''}
            </option>
          ))}
        </select>
        <span className="text-muted-foreground">
          {order.id === 'name' ? 'By name, within each cluster.' : `Within each cluster: ${order.words}.`}
        </span>
        {every.some((n) => n.cpu_busy_percent != null || n.memory_used_percent != null) && (
          <span className="sm:ml-auto"><UseLegend held={every.some((x) => x.memory_from === 'free')} /></span>
        )}
      </div>
      {(filtered || (view.cluster && !named.length)) && (
        <p className="text-xs rounded-md border border-border bg-card px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1">
          {view.cluster && !named.length
            ? <span className="text-amber-400">No cluster called {view.cluster} is reporting; every cluster is shown.</span>
            : <span>Showing {viewLabel({ ...view, sort: null, cluster: named.length ? view.cluster : null }) || 'some nodes'}.</span>}
          {filtered && <Link to={view.sort ? `/nodes?sort=${view.sort}` : '/nodes'} className="text-brand-400 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 rounded">Show every node</Link>}
        </p>
      )}
      {view.node && !target && (
        <p className="text-xs text-amber-400">{view.node} isn&apos;t in its cluster&apos;s latest reading.</p>
      )}
      <div className="space-y-4">
        {sections.map(({ c, nodes }) => (
          <ClusterSection key={c.cluster} c={c} nodes={nodes} openNode={openNode} sort={view.sort}
                          maintenance={inMaintenance[c.site] || inMaintenance[c.cluster]}
                          onOpen={setOpenNode}
                          pointed={target?.cluster === c.cluster ? view.node : null} pointedRef={pointedRef} />
        ))}
        {!sections.length && <p className="text-sm text-muted-foreground">No nodes match.</p>}
      </div>
      {openNode && <NodePanel node={openNode} onClose={close} staff={staff} />}
    </div>
  )
}

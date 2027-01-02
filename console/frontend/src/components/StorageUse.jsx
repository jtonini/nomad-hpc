// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Who holds each storage server's space (fix 49), from nomad's storage_use
// collector: Diagnostics > Storage (each path, its largest holders, their
// folders), My Lab > Storage (each member, and where their data is), My
// Activity (your own). Every panel and line says what time its figures are
// for, and the change has a period (7, 30, 90 days). The API decides who
// sees what.
import { MachineName } from '@/components/common/MachineName'
import { Fragment, useEffect, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { useLocation } from 'react-router-dom'
import { Check, ChevronDown, ChevronRight, Copy, HardDrive, Loader2, AlertTriangle } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'
import { SortTh } from '@/components/common/SortTh'
import { nextSort, sortRows } from '@/lib/sort'
import { fmtChange, fmtDay, fmtSize, fmtWhen, parseSize } from '@/lib/storage'
import { otherRuler } from '@/lib/units'
import { useBinary } from '@/hooks/useUnits'
import { changeTone, deviceWords, leftWords, notReached, placeTable, planRow, repeatWords, summary } from '@/lib/labCleanup'
import { asideOffer, canOnce, changesFor, coveredBy, destKey, destinationsFor, entrySize, folderRows, goingTo, nasOf, planSaves, preferValues, roomWords, startMode, startValue, withChanges } from '@/lib/moves'
import { cellParts, nightLabel, nightTone, nightWords, personLine } from '@/lib/backups'
import { ageWords, backupRow, barWords, lineSize, oldWords, otherRulerShort, recentWords, shortDay, sortLines, whenWords } from '@/lib/myStorage'
import { ScrollBox } from '@/components/common/ScrollBox'
import { InlineDetail } from '@/hooks/useWide'
import { allOf, lastWords, onceWords, pickedWords, picksOf, samePicks, savedWords, statusWords, toggled } from '@/lib/nasCopies'
import { fingerprintWords, groupWords, kindWords, moreWords, placeWords, seenWords, summaryWords } from '@/lib/storageCopies'

export const PERIODS = [7, 30, 90]
const SHOWN = 25
const q = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v != null)).toString()

function Toggle({ label, options, value, onChange }) {
  return (
    <div className="flex rounded-md border border-border overflow-hidden text-xs" role="group" aria-label={label}>
      {options.map(([v, text, title]) => (
        <button key={String(v)} onClick={() => onChange(v)} aria-pressed={v === value} title={title}
                className={cn('px-3 py-2.5 sm:px-2.5 sm:py-1', v === value
                  ? 'bg-brand-500/20 text-foreground font-medium' : 'text-muted-foreground hover:text-foreground')}>
          {text}
        </button>
      ))}
    </div>
  )
}

export function Period({ days, setDays }) {
  return <Toggle label="Period of the change" value={days} onChange={setDays}
                 options={PERIODS.map((d) => [d, `${d} days`])} />
}

// Fix 136: one choice for every page (useBinary), TB unless the site says otherwise.
function Units({ binary, setBinary }) {
  return <Toggle label="Units" value={binary} onChange={setBinary}
                 options={[[false, 'TB', 'Counts in 1000s, as disks are sold and as Macs and phones count'],
                           [true, 'TiB', 'Counts in 1024s, as du -h and df -h do on the clusters']]} />
}

// The scans' dates and reach, for a path.
function scanLine(coverage) {
  if (!coverage?.tops) return 'No folder scan yet: how old the data is shows after the first nightly scan.'
  return `Folder figures from scans of ${fmtDay(coverage.oldest)} to ${fmtDay(coverage.newest)}: ${coverage.recent} of `
    + `${coverage.tops} top folders scanned in the last ${coverage.days} days`
    + (coverage.unfinished ? `; ${coverage.unfinished} too big to finish in one night` : '')
    + (coverage.denied ? `; ${coverage.denied.toLocaleString()} files or folders the scan couldn't read` : '') + '.'
}

// What time the figures are for. Always shown, above the figures.
function When({ asOf, comparedWith, days, coverage, byScan }) {
  return (
    <div className="rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground space-y-0.5">
      {byScan ? (
        <p>No per-owner counts on this filesystem: the figures are what the scans found in each owner's folders.</p>
      ) : (
        <p>
          <span className="font-medium text-foreground">As of {fmtWhen(asOf)}.</span>{' '}
          {comparedWith
            ? <>Change over {days} days: since {fmtWhen(comparedWith)}.</>
            : <>No reading from {days} days back yet, so no change is shown.</>}
        </p>
      )}
      <p>{scanLine(coverage)}</p>
    </div>
  )
}

function Head({ children, help, right }) {
  return (
    <th className={cn('pb-1 pr-3 font-medium whitespace-nowrap', right ? 'text-right' : 'text-left')}>
      <span className={cn('inline-flex items-center gap-1', right && 'justify-end')}>
        {children}{help && <InfoTip label={`What "${children}" means`}>{help}</InfoTip>}
      </span>
    </th>
  )
}

const NUM = 'py-1 pr-3 text-right tabular-nums whitespace-nowrap'
// What hasn't changed in a year, on a bar: stripes, so it reads without colour too.
const OLD = { backgroundImage: 'repeating-linear-gradient(135deg, rgb(99 102 241 / 0.6) 0 3px, transparent 3px 6px)' }

function Loading() {
  return <div className="flex items-center text-sm text-muted-foreground py-2"><Loader2 className="h-4 w-4 animate-spin mr-2" /> Loading...</div>
}

// The first cell of a row that opens: a button, so it opens from the keyboard too.
function Opener({ open, onToggle, children }) {
  return (
    <button onClick={(e) => { e.stopPropagation(); onToggle() }} aria-expanded={open}
            className="inline-flex items-center gap-1 text-left hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-brand-500 rounded-sm">
      {open ? <ChevronDown className="h-3 w-3 shrink-0" /> : <ChevronRight className="h-3 w-3 shrink-0" />}
      {children}
    </button>
  )
}

function quota(r, binary) {
  const qv = r.hard_bytes || r.soft_bytes
  if (qv) return fmtSize(qv, binary)
  return (r.quotas || []).length ? 'several' : 'none'
}

function change(r, binary) {
  if (r.new) return <span title="Not in the reading the change is from">{fmtChange(r.change_bytes, binary)} (new)</span>
  return fmtChange(r.change_bytes, binary)
}

function Name({ r }) {
  if (r.named) return r.label
  return (
    <span className="italic" title="An account neither the server nor NØMAÐ can name: often one since deleted">
      {r.label}
    </span>
  )
}

// One owner's top folders on a path and the folders inside them.
export function OwnerFolders({ url, binary }) {
  const { data, loading, error } = useApi(url)
  if (loading && !data) return <Loading />
  if (error) return <p className="text-xs text-destructive">{error}</p>
  if (data?.error) return <p className="text-xs text-muted-foreground">{data.error}</p>
  const tops = data?.tops || []
  if (!tops.length) {
    return <p className="text-xs text-muted-foreground">No scan of their folders yet: the nightly scan adds them.</p>
  }
  const [age1, age2] = data.ages?.length ? data.ages : [180, 365]
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">
        Scanned {fmtDay(data.scanned_at)}{data.scanned_to && data.scanned_to !== data.scanned_at ? ` to ${fmtDay(data.scanned_to)}` : ''}
        {data.complete ? '' : '; some scans stopped at their time limit, so these are partial'}.
      </p>
      {tops.map((t) => (
        <div key={t.top}>
          <p className="text-xs font-mono mb-1">{data.path.replace(/\/$/, '')}/{t.top}</p>
          {/* Many folders: a box about 12 rows tall that scrolls inside (the page rules). */}
          <ScrollBox label={`Folders in ${t.top}`} rowRem={1.75}>
          <table className="w-full text-xs">
            <thead className="text-muted-foreground">
              <tr>
                <Head>Folder</Head>
                <Head right>Size</Head>
                <Head right>Files</Head>
                <Head right help={`Of the folder, what hasn't changed in ${age1} days.`}>{`>${age1} days`}</Head>
                <Head right help={`Of the folder, what hasn't changed in ${age2} days.`}>{`>${age2} days`}</Head>
                <Head right help="The latest change to any file in it.">Newest change</Head>
              </tr>
            </thead>
            <tbody>
              {t.folders.map((f) => (
                <tr key={f.folder} className="border-t border-border/50">
                  <td className="py-1 pr-3 font-mono whitespace-nowrap">
                    {f.line_breaks ? <span className="italic">names with line breaks</span>
                      : f.folder === '.' ? <span className="italic">files directly in it</span> : f.folder}
                  </td>
                  <td className={NUM}>{fmtSize(f.bytes, binary)}</td>
                  <td className={NUM}>{(f.files ?? 0).toLocaleString()}</td>
                  <td className={NUM}>{fmtSize(f.older1_bytes, binary)}</td>
                  <td className={NUM}>{fmtSize(f.older2_bytes, binary)}</td>
                  <td className="py-1 text-right tabular-nums whitespace-nowrap">{fmtDay(f.newest)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </ScrollBox>
        </div>
      ))}
    </div>
  )
}

// Who holds a path's space, largest first (Diagnostics > Storage).
export function Holders({ server, path, binary }) {
  const [days, setDays] = useState(30)
  const [over, setOver] = useState('')
  const [all, setAll] = useState(false)
  const [open, setOpen] = useState(null)
  const [copied, setCopied] = useState(false)
  const { data, loading, error } = useApi(`/diagnostics/storage-use/holders?${q({ server, path, days })}`)
  const limit = parseSize(over, binary)
  const rows = (data?.rows || []).filter((r) => limit == null || (r.used_bytes || 0) > limit)
  const shown = all || limit != null ? rows : rows.slice(0, SHOWN)
  const scanned = rows.some((r) => r.scan)
  const ages = rows.find((r) => r.scan?.ages?.length)?.scan.ages || [180, 365]
  // No quotas set (as at many sites): no column of "none".
  const quotas = rows.some((r) => r.hard_bytes || r.soft_bytes || (r.quotas || []).length)
  const toggle = (name) => setOpen(open === name ? null : name)

  const copy = async () => {
    const head = [
      `# ${server}:${path}` + (data.by_scan ? ', from the scans' : `, as of ${fmtWhen(data.as_of)}`)
        + (data.compared_with ? `; change over ${days} days, since ${fmtWhen(data.compared_with)}` : '')
        + (limit != null ? `; more than ${fmtSize(limit, binary)}` : ''),
      'folders\towner\tused\tlast job\tchange']
    const lines = rows.map((r) => [
      (r.scan?.tops || []).map((t) => `${path.replace(/\/$/, '')}/${t}`).join(',') || `${server}:${path}`,
      r.label, fmtSize(r.used_bytes, binary), r.last_job ? fmtDay(r.last_job) : 'none',
      fmtChange(r.change_bytes, binary) + (r.new ? ' (new)' : '')].join('\t'))
    try {
      await navigator.clipboard.writeText([...head, ...lines].join('\n'))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { /* no clipboard here */ }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Period days={days} setDays={setDays} />
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          More than
          <input value={over} onChange={(e) => setOver(e.target.value)} placeholder={binary ? '1T, 500G' : '1T, 500GB'}
                 aria-invalid={Boolean(over && limit == null)}
                 className={cn('w-24 rounded-md border bg-background px-2 py-1 text-xs text-foreground',
                   over && limit == null ? 'border-destructive' : 'border-border')} />
          <InfoTip label="How sizes are written">
            TB, GB, MB count in powers of 1000; TiB, GiB, MiB in powers of 1024, as du -h and xfs_quota -h
            write sizes. A bare letter (1T, 500G) is in the units shown: {binary ? 'TiB' : 'TB'} now.
          </InfoTip>
        </label>
        <button onClick={copy} disabled={!rows.length}
                className="ml-auto inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground disabled:opacity-50">
          {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? 'Copied' : `Copy the list (${rows.length})`}
        </button>
      </div>
      {loading && !data && <Loading />}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data?.error && <p className="text-sm text-muted-foreground">{data.error}</p>}
      {data?.available === false && <p className="text-sm text-muted-foreground">{data.message}</p>}
      {data && !data.error && data.available !== false && (
        <>
          <When asOf={data.as_of} comparedWith={data.compared_with} days={days} coverage={data.coverage} byScan={data.by_scan} />
          {!rows.length ? (
            <p className="text-sm text-muted-foreground">{limit != null ? 'No one holds more than that here.' : 'No owners in the readings yet.'}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-muted-foreground">
                  <tr>
                    <Head>Owner</Head>
                    <Head right>{data.by_scan ? 'Scanned' : 'Used'}</Head>
                    {!data.by_scan && <Head right help={data.compared_with ? `Since ${fmtWhen(data.compared_with)}.` : 'No reading that old yet.'}>{`${days}-day change`}</Head>}
                    {!data.by_scan && quotas && <Head right>Quota</Head>}
                    {scanned && <Head right help={`What hasn't changed in ${ages[1]} days, in the folders they own.`}>{`>${ages[1]} days`}</Head>}
                    {scanned && <Head right help="The latest change to any file in their folders.">Newest change</Head>}
                    <Head right help="Their latest job on any cluster NØMAÐ collects. None can also mean someone who only uses the storage.">Last job</Head>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r) => (
                    <Fragment key={r.name}>
                      <tr className="border-t border-border/50 cursor-pointer hover:bg-muted/30" onClick={() => toggle(r.name)}>
                        <td className="py-1 pr-3 font-mono whitespace-nowrap">
                          <Opener open={open === r.name} onToggle={() => toggle(r.name)}><Name r={r} /></Opener>
                        </td>
                        <td className={NUM}>{fmtSize(r.used_bytes, binary)}</td>
                        {!data.by_scan && <td className={NUM}>{change(r, binary)}</td>}
                        {!data.by_scan && quotas && <td className={NUM}>{quota(r, binary)}</td>}
                        {scanned && <td className={NUM}>{r.scan ? fmtSize(r.scan.older2_bytes, binary) : '—'}</td>}
                        {scanned && <td className={NUM}>{r.scan ? fmtDay(r.scan.newest) : '—'}</td>}
                        <td className="py-1 text-right tabular-nums whitespace-nowrap">{r.last_job ? fmtDay(r.last_job) : 'none'}</td>
                      </tr>
                      {open === r.name && (
                        <tr>
                          <td colSpan={7} className="pb-3 pt-1 pl-5">
                            <OwnerFolders binary={binary}
                                          url={`/diagnostics/storage-use/folders?${q({ server, path, name: r.name })}`} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
              {shown.length < rows.length && (
                <button onClick={() => setAll(true)} className="mt-2 text-xs text-brand-500 hover:underline">
                  Show all {rows.length} ({fmtSize(rows.slice(SHOWN).reduce((s, r) => s + (r.used_bytes || 0), 0), binary)} more)
                </button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}

// A server's paths (Diagnostics > Storage): click one for its holders.
export function ServerSpace({ server, initialPath = null }) {
  // A link can name the path to open (the Dashboard's storage rows, fix 51).
  const [open, setOpen] = useState(
    initialPath && server.paths.some((p) => p.path === initialPath) ? initialPath
      : server.paths.length === 1 ? server.paths[0].path : null)
  const [binary, setBinary] = useBinary()
  const ran = server.usage?.run_by
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold flex items-center gap-1">
          Who holds the space
          <InfoTip label="Where these figures come from">
            nomad-storage.sh on the server reads each owner's space from the filesystem's own accounting every
            hour or so{ran ? ` (run by ${ran})` : ''}, and scans the folders nightly; the storage_use collector
            picks the readings up. Click a path for its largest holders, and a holder for their folders.
          </InfoTip>
        </h4>
        <Units binary={binary} setBinary={setBinary} />
      </div>
      {server.copy_of && (
        <p className="text-xs text-muted-foreground">Holds copies of {server.copy_of}'s files: shown here, never added to anyone's totals.</p>
      )}
      {(server.sites || []).length > 1 && (
        <p className="text-xs text-amber-400">Read by {server.sites.length} sites; only the latest one's readings are shown.</p>
      )}
      {server.paths.map((p) => {
        const pct = p.used_bytes && p.total_bytes ? Math.round((100 * p.used_bytes) / p.total_bytes) : null
        return (
          <div key={p.path} className="rounded-md border border-border">
            <button onClick={() => setOpen(open === p.path ? null : p.path)} aria-expanded={open === p.path}
                    className="w-full text-left px-3 py-2 hover:bg-muted/30 flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
              <span className="inline-flex items-center gap-1 font-mono text-sm">
                {open === p.path ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                {p.path}
              </span>
              <span className="text-xs text-muted-foreground">
                {p.fs || '?'}
                {p.total_bytes ? ` · ${fmtSize(p.used_bytes, binary)} of ${fmtSize(p.total_bytes, binary)}${pct != null ? ` (${pct}%)` : ''}` : ''}
                {` · read ${fmtWhen(p.read_at)}`}
              </span>
            </button>
            {open === p.path && (
              <div className="border-t border-border px-3 py-3 space-y-2">
                {p.covers && <p className="text-xs text-muted-foreground">The per-owner counts are of everything at {p.covers}, not only this path.</p>}
                {p.errors && <p className="text-xs text-amber-400">Not read: {p.errors}</p>}
                {!p.accounting && p.note && <p className="text-xs text-muted-foreground">{p.note}</p>}
                <Holders server={server.server} path={p.path} binary={binary} />
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

function Section({ title, help, days, setDays, extra, children, id }) {
  return (
    <section id={id} className="rounded-lg border border-border bg-card p-4 sm:p-5 space-y-3 scroll-mt-20">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-base font-semibold">
          <HardDrive className="h-4 w-4 text-brand-500" /> {title}
          {help && <InfoTip label={`What "${title}" shows`}>{help}</InfoTip>}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {extra}
          {setDays && <Period days={days} setDays={setDays} />}
        </div>
      </div>
      {children}
    </section>
  )
}

// A line's size as a bar (nomad 1.82.0): its length against the largest
// line's, and the part of it that hasn't changed in a year in a lighter shade.
// Said in words for screen readers and on hover.
function Bar({ p, binary, age, copy, className }) {
  const words = barWords(p, binary, age)
  const width = p.share > 0 ? Math.max(2, Math.round(100 * p.share)) : 0
  const recent = p.old == null ? 100 : Math.round(100 * (1 - p.old))
  return (
    <span className={cn('h-2.5 rounded-sm bg-muted/40 overflow-hidden', className)} role="img" aria-label={words} title={words}>
      <span className="flex h-full" style={{ width: `${width}%` }}>
        {copy ? <span className="h-full w-full bg-muted-foreground/45" /> : (
          <>
            <span className="h-full bg-brand-500" style={{ width: `${recent}%` }} />
            <span className="h-full flex-1" style={OLD} />
          </>
        )}
      </span>
    </span>
  )
}

// Save to NAS… from a person's lines (1.98.0): on the Members page and in
// My lab > Storage's members, for the lab's PI and research assistants, on
// a shared place of theirs (the lab's data in shared places: the same line
// as Data in shared places'). Nothing is asked until it is opened.
function useSaveToNas(person) {
  const { data } = useApi('/storage/lab/cleanup')
  const [copies, setCopies] = useState(null)
  const [asked, setAsked] = useState(false)
  const askCopies = (again = false) => {
    if (asked && !again) return
    setAsked(true)
    fetch('/api/storage/lab/nas-copies').then((r) => r.json()).then(setCopies).catch(() => setCopies({ copies: [] }))
  }
  if (!data?.can_move) return null
  return {
    rows: (data.rows || []).filter((r) => !r.own && r.person === person),
    rowFor: (p) => (data.rows || []).find((r) => !r.own && r.person === person && r.server === p.server && r.path === p.path) || null,
    devices: data.devices || [],
    copies,
    askCopies,
    onSaved: () => askCopies(true),
  }
}

function PersonSave({ person, p, binary }) {
  const ctx = useSaveToNas(person)
  const [open, setOpen] = useState(false)
  const row = ctx?.rowFor(p)
  if (!row) return null
  return (
    <div className="mb-2">
      {open ? (
        <MoveTo row={row} devices={ctx.devices} copies={ctx.copies} binary={binary} onSaved={ctx.onSaved} onClose={() => setOpen(false)} />
      ) : (
        <button type="button" className="rounded border border-border px-2 py-0.5 text-xs hover:bg-accent"
                onClick={() => { setOpen(true); ctx.askCopies() }}>
          Save to NAS…
        </button>
      )}
    </div>
  )
}

// Set aside (1.99.0): the lab's folders set aside, each with when it is emptied; Put back, or Empty
// now (its name typed back). For the PI and the lab's research assistants. ``owner``: one person's
// alone (the hand-over), shown without its own section.
const ASIDE_NEXT = {
  'set aside': (r) => `emptied on ${fmtDay(r.empty_after)}`,
  emptying: () => 'being emptied now',
  emptied: (r) => `emptied ${fmtDay(r.done_at || r.emptying_at)}`,
  'put back': (r) => `put back ${fmtDay(r.done_at)}`,
}

export function SetAsideList({ owner = null }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(null)
  const [said, setSaid] = useState(null)
  const [failed, setFailed] = useState(null)
  const [confirming, setConfirming] = useState(null)
  const [typed, setTyped] = useState('')
  useEffect(() => {
    let live = true
    const load = () => fetch('/api/storage/lab/nas-copies/set-aside').then((r) => r.json())
      .then((d) => { if (live) setData(d) }).catch(() => { if (live) setData({ set_aside: [] }) })
    load()
    window.addEventListener('nomad:set-aside', load)
    return () => { live = false; window.removeEventListener('nomad:set-aside', load) }
  }, [])
  const recs = (data?.set_aside || []).filter((r) => !owner || r.owner === owner)
  if (!recs.length) return null
  const keyOf = (r) => `${r.site}:${r.nas_copy}:${r.root}:${r.entry}:${r.at}`
  const act = async (r, what, confirm = null) => {
    setBusy(keyOf(r))
    setFailed(null)
    setSaid(null)
    try {
      const res = await fetch(`/api/storage/lab/nas-copies/set-aside/${what}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ site: r.site, nas: r.nas_copy, lead: r.lead, root: r.root, entry: r.entry, confirm }),
      })
      const got = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : `HTTP ${res.status}`)
      setSaid(what === 'put-back' ? `${r.name} is back in ${r.site}:${r.root}, as it was.`
        : `${r.name} is being emptied on ${r.site}. The copy on ${r.nas} stays.`)
      setConfirming(null)
      setTyped('')
      window.dispatchEvent(new Event('nomad:set-aside'))
      window.dispatchEvent(new Event('nomad:nas-copies-picked'))
    } catch (e) {
      setFailed(`${r.name}: ${e.message}`)
    }
    setBusy(null)
  }
  const table = (
    <div className="space-y-2">
      <table className="w-full text-xs">
        <thead className="text-muted-foreground">
          <tr>
            <Head>Folder</Head>
            {!owner && <Head>Whose</Head>}
            <Head>Where</Head>
            <Head help="When it was renamed, where it was, to a hidden name.">Set aside</Head>
            <Head help="Until this date it can be put back as it was; then it is emptied on the cluster for good. The copy on your lab's NAS stays.">Next</Head>
            <th className="py-1"><span className="sr-only">Put back or empty</span></th>
          </tr>
        </thead>
        <tbody>
          {recs.map((r) => {
            const k = keyOf(r)
            const live = r.state === 'set aside'
            return (
              <Fragment key={k}>
                <tr className={cn('border-t border-border/50', !live && 'text-muted-foreground')}>
                  <td className="py-1 pr-3 font-mono">{r.name}</td>
                  {!owner && <td className="py-1 pr-3 font-mono">{r.owner}</td>}
                  <td className="py-1 pr-3"><MachineName name={r.site} />:{r.root}</td>
                  <td className="py-1 pr-3">{fmtDay(r.at)}</td>
                  <td className="py-1 pr-3">{(ASIDE_NEXT[r.state] || (() => r.state))(r)}{r.problem ? ` (${r.problem})` : ''}</td>
                  <td className="whitespace-nowrap py-1 text-right">
                    {live && (
                      <>
                        <button type="button" disabled={busy === k} onClick={() => act(r, 'put-back')}
                                className="rounded border border-border px-1.5 hover:bg-accent disabled:opacity-50">Put back</button>
                        <button type="button" disabled={busy === k} onClick={() => { setConfirming(k); setTyped('') }}
                                className="ml-1 rounded border border-border px-1.5 text-muted-foreground hover:border-destructive hover:text-destructive disabled:opacity-50">Empty now…</button>
                      </>
                    )}
                  </td>
                </tr>
                {confirming === k && (
                  <tr>
                    <td colSpan={owner ? 5 : 6} className="pb-2">
                      <div className="space-y-1.5 rounded-md border border-destructive/50 bg-destructive/5 p-2">
                        <p>Empty <span className="font-mono">{r.name}</span> on {r.site} now, rather than on {fmtDay(r.empty_after)}? It can't be put back after this. The copy on {r.nas} stays.</p>
                        <label className="flex flex-wrap items-center gap-2">
                          <span>Type its name to empty it:</span>
                          <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label={`Type ${r.name} to empty it`}
                                 className="rounded border border-border bg-background px-1.5 py-0.5 font-mono" />
                        </label>
                        <div className="flex gap-3">
                          <button type="button" disabled={busy === k || typed !== r.name} onClick={() => act(r, 'empty', typed)}
                                  className="rounded-md border border-destructive px-2 py-0.5 font-medium text-destructive disabled:opacity-50">
                            Empty it now
                          </button>
                          <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => setConfirming(null)}>Cancel</button>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
      {said && <p className="text-xs text-emerald-600 dark:text-emerald-400" role="status">{said}</p>}
      {failed && <p className="text-xs text-destructive" role="alert">{failed}</p>}
    </div>
  )
  if (owner) return table
  return (
    <Section title="Set aside"
             help="Folders set aside from shared places. Each was copied whole to your lab's NAS, then renamed, where it was, to a hidden name: nothing was removed then. Put back renames it back as it was. On the date shown it is emptied on the cluster for good; the copy on your NAS stays.">
      {table}
    </Section>
  )
}

// Bring it back (1.100.0): a folder your lab's NAS holds a copy of, back on the cluster, from its newest
// copy or an older one (the NAS's snapshots), into a new folder beside where it was (inside it, where
// that place takes no new folder), written as its owner's. Nothing there is written over; the folder
// itself, if it is still there, isn't touched. The NAS takes it within about 10 minutes.
const BACK_STATE = {
  asked: (r) => `asked ${fmtWhen(r.at)}: the NAS takes it within about 10 minutes`,
  bringing: (r) => `coming back since ${fmtWhen(r.started)}`,
  'brought back': (r) => `brought back ${fmtWhen(r.done_at)}${r.sent != null ? `: ${r.sent} file${r.sent === 1 ? '' : 's'}` : ''}${r.unreadable ? `, ${r.unreadable} not written` : ''}`,
  failed: (r) => `not brought back: ${r.error || 'the NAS said it failed'}`,
  'called off': (r) => `called off ${fmtWhen(r.done_at)}`,
}

function backFrom(r) {
  return r.snapshot ? `its copy of ${fmtWhen(r.snapshot_at || r.snapshot)}` : `its newest copy (${fmtDay(r.copied_at)})`
}

function stamp(now = new Date()) {
  const p = (n) => String(n).padStart(2, '0')
  return `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}`
}

export function BringBack({ owner = null }) {
  const [data, setData] = useState(null)
  const [open, setOpen] = useState(null)
  const [from, setFrom] = useState('')
  const [busy, setBusy] = useState(null)
  const [said, setSaid] = useState(null)
  const [failed, setFailed] = useState(null)
  const [find, setFind] = useState('')
  useEffect(() => {
    let live = true
    let timer = null
    const load = () => fetch('/api/storage/lab/nas-copies/bring-back').then((r) => r.json())
      .then((d) => {
        if (!live) return
        setData(d)
        clearTimeout(timer)
        // while one is waiting or coming back, look again each minute
        if ((d.asked || []).some((r) => r.state === 'asked' || r.state === 'bringing')) timer = setTimeout(load, 60000)
      })
      .catch(() => { if (live) setData({ copies: [], asked: [] }) })
    load()
    window.addEventListener('nomad:bring-back', load)
    return () => { live = false; clearTimeout(timer); window.removeEventListener('nomad:bring-back', load) }
  }, [])
  const copies = data?.copies || []
  const asked = (data?.asked || []).filter((r) => !owner || r.owner === owner)
  const shown = (f) => (!owner || f.owner === owner) && (!find || `${f.name} ${f.owner}`.toLowerCase().includes(find.toLowerCase()))
  const count = copies.reduce((n, c) => n + c.roots.reduce((m, r) => m + r.folders.filter((f) => !owner || f.owner === owner).length, 0), 0)
  if (!count && !asked.length) return null
  const waiting = (c, root, f) => asked.find((r) => r.site === c.site && r.nas_copy === c.nas_copy && r.root === root
    && r.entry === f.id && (r.state === 'asked' || r.state === 'bringing'))
  const ask = async (c, root, f) => {
    const k = `${c.site}:${c.nas_copy}:${root}:${f.id}`
    setBusy(k)
    setFailed(null)
    setSaid(null)
    try {
      const res = await fetch('/api/storage/lab/nas-copies/bring-back', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ site: c.site, nas: c.nas_copy, lead: c.lead, root, entry: f.id, snapshot: from }),
      })
      const got = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : `HTTP ${res.status}`)
      setSaid(`${f.name}: asked. It comes back into ${got.record?.into || 'a new folder'}, in ${c.site}:${root}, within about 10 minutes (longer for a big folder).`)
      setOpen(null)
      window.dispatchEvent(new Event('nomad:bring-back'))
    } catch (e) {
      setFailed(`${f.name}: ${e.message}`)
    }
    setBusy(null)
  }
  const callOff = async (r) => {
    setBusy(r.id)
    setFailed(null)
    try {
      const res = await fetch('/api/storage/lab/nas-copies/bring-back/cancel', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ site: r.site, nas: r.nas_copy, lead: r.lead, id: r.id }),
      })
      const got = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : `HTTP ${res.status}`)
      setSaid(`${r.name}: called off.`)
      window.dispatchEvent(new Event('nomad:bring-back'))
    } catch (e) {
      setFailed(`${r.name}: ${e.message}`)
    }
    setBusy(null)
  }
  const body = (
    <div className="space-y-3 text-xs">
      {asked.length > 0 && (
        <table className="w-full">
          <thead className="text-muted-foreground">
            <tr>
              <Head>Folder</Head>
              <Head help="The copy it comes back from: the newest one on your lab's NAS, or an older one (a snapshot the NAS keeps).">From</Head>
              <Head help="The new folder it comes into. Nothing there is written over, and the folder itself isn't touched.">Into</Head>
              <Head>How it went</Head>
              <th className="py-1"><span className="sr-only">Call off</span></th>
            </tr>
          </thead>
          <tbody>
            {asked.map((r) => (
              <tr key={`${r.site}:${r.nas_copy}:${r.id}`} className={cn('border-t border-border/50',
                !['asked', 'bringing'].includes(r.state) && 'text-muted-foreground')}>
                <td className="py-1 pr-3 font-mono">{r.name}</td>
                <td className="py-1 pr-3">{r.nas}: {backFrom(r)}</td>
                <td className="py-1 pr-3"><MachineName name={r.site} />:{r.root}/<span className="font-mono">{r.into}</span></td>
                <td className={cn('py-1 pr-3', r.state === 'failed' && 'text-destructive')}>{(BACK_STATE[r.state] || (() => r.state))(r)}</td>
                <td className="whitespace-nowrap py-1 text-right">
                  {r.state === 'asked' && (
                    <button type="button" disabled={busy === r.id} onClick={() => callOff(r)}
                            className="rounded border border-border px-1.5 hover:bg-accent disabled:opacity-50">Call off</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {count > 12 && (
        <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a folder or a person"
               aria-label="Find a folder or a person" className="w-64 rounded border border-border bg-background px-2 py-1" />
      )}
      {copies.map((c) => c.roots.map((root) => {
        const rows = root.folders.filter(shown)
        if (!rows.length) return null
        return (
          <div key={`${c.site}:${c.nas_copy}:${root.root}`} className="space-y-1">
            <p className="font-medium">On {c.nas}, copied from <MachineName name={c.site} />:{root.root}</p>
            <table className="w-full">
              <thead className="text-muted-foreground">
                <tr>
                  <Head>Folder</Head>
                  {!owner && <Head>Whose</Head>}
                  <Head help="When the NAS last copied it (it keeps what it copied, even after the folder is gone from the cluster).">Newest copy</Head>
                  <th className="py-1"><span className="sr-only">Bring it back</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((f) => {
                  const k = `${c.site}:${c.nas_copy}:${root.root}:${f.id}`
                  const w = waiting(c, root.root, f)
                  return (
                    <Fragment key={k}>
                      <tr className="border-t border-border/50">
                        <td className="py-1 pr-3 font-mono">{f.name}</td>
                        {!owner && <td className="py-1 pr-3 font-mono">{f.owner}</td>}
                        <td className="py-1 pr-3">{fmtDay(f.copied_at)}{f.unreadable ? ` (${f.unreadable} of its files couldn't be read, so they aren't on the NAS)` : ''}</td>
                        <td className="whitespace-nowrap py-1 text-right">
                          {w ? <span className="text-muted-foreground">{w.state === 'asked' ? 'asked' : 'coming back'}</span> : (
                            <button type="button" onClick={() => { setOpen(open === k ? null : k); setFrom('') }}
                                    aria-expanded={open === k}
                                    className="rounded border border-border px-1.5 hover:bg-accent">Bring it back…</button>
                          )}
                        </td>
                      </tr>
                      {open === k && (
                        <tr>
                          <td colSpan={owner ? 3 : 4} className="pb-2">
                            <div className="space-y-1.5 rounded-md border border-border bg-muted/30 p-2">
                              <label className="flex flex-wrap items-center gap-2">
                                <span>From:</span>
                                <select value={from} onChange={(e) => setFrom(e.target.value)} aria-label={`Which copy of ${f.name}`}
                                        className="rounded border border-border bg-background px-1.5 py-0.5">
                                  <option value="">its newest copy ({fmtDay(f.copied_at)})</option>
                                  {root.snapshots.map((sn) => (
                                    <option key={sn.name} value={sn.name}>an older copy: {sn.at ? fmtWhen(sn.at) : sn.name}</option>
                                  ))}
                                </select>
                              </label>
                              <p>
                                It comes into a new folder, <span className="font-mono">{f.name}.brought-back.{stamp()}</span>, beside <span className="font-mono">{f.name}</span> in <MachineName name={c.site} />:{root.root} (or inside it, where {root.root} takes no new folder), as {f.owner ? <span className="font-mono">{f.owner}</span> : 'its owner'}'s. Nothing there is written over, and <span className="font-mono">{f.name}</span> itself, if it is still there, isn't touched.
                              </p>
                              <p className="text-muted-foreground">The NAS takes it within about 10 minutes; a big folder takes longer to come. {f.owner ? 'Its owner is emailed.' : ''}</p>
                              <div className="flex gap-3">
                                <button type="button" disabled={busy === k} onClick={() => ask(c, root.root, f)}
                                        className="rounded-md border border-primary px-2 py-0.5 font-medium text-primary disabled:opacity-50">
                                  Bring it back
                                </button>
                                <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => setOpen(null)}>Cancel</button>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )
      }))}
      {said && <p className="text-emerald-600 dark:text-emerald-400" role="status">{said}</p>}
      {failed && <p className="text-destructive" role="alert">{failed}</p>}
    </div>
  )
  if (owner) return body
  return (
    <Section title="Bring it back"
             help="The folders your lab's NAS holds a copy of. Bring it back… copies one back to the cluster, from its newest copy or an older one the NAS keeps, into a new folder beside where it was, as its owner's. Nothing on the cluster is written over, and nothing on the NAS changes.">
      {body}
    </Section>
  )
}

// When someone leaves (1.99.0): everything they have in shared places, each place's folders saved to
// the lab's NAS once (Save to NAS…, set to Once), how each copy went, and Set aside once it is whole.
export function HandOver({ person }) {
  const ctx = useSaveToNas(person)
  const [binary] = useBinary()
  const [open, setOpen] = useState(null)
  if (!ctx) return null
  const rows = ctx.rows
  if (!rows.length) {
    return <p className="text-[12px] text-muted-foreground">NØMAÐ's scans find nothing of <span className="font-mono">{person}</span>'s in shared places.</p>
  }
  return (
    <div className="space-y-2 text-xs">
      <p className="text-muted-foreground">
        Everything of <span className="font-mono">{person}</span>'s in shared places. Save to NAS… copies it to your lab's NAS (set to Once: copied that night, then kept as it is); once a copy is whole, Set aside… clears the space here, and it can be put back for 30 days.
      </p>
      <table className="w-full">
        <tbody>
          {rows.map((r) => {
            const k = `${r.server}:${r.path}`
            return (
              <Fragment key={k}>
                <tr className="border-t border-border/50">
                  <td className="py-1 pr-3"><MachineName name={r.server} />:{r.path}</td>
                  <td className={NUM}>{fmtSize(r.bytes, binary)}</td>
                  <td className={cn(NUM, 'text-muted-foreground')}>{r.unchanged_bytes > 0 ? `${fmtSize(r.unchanged_bytes, binary)} unchanged a year` : ''}</td>
                  <td className="py-1 text-right">
                    <button type="button" onClick={() => { setOpen(open === k ? null : k); ctx.askCopies() }}
                            className="rounded border border-border px-2 py-0.5 hover:bg-accent">Save to NAS…</button>
                  </td>
                </tr>
                {open === k && (
                  <tr>
                    <td colSpan={4} className="pb-2">
                      <MoveTo row={r} devices={ctx.devices} copies={ctx.copies} binary={binary} defaultMode="once"
                              onSaved={ctx.onSaved} onClose={() => setOpen(null)} />
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
      <SetAsideList owner={person} />
    </div>
  )
}

function PathRow({ p, binary, quotas, age, open, toggle, folderUrl, copy, saveFor }) {
  const k = `${p.server}:${p.path}`
  const quiet = !p.change_bytes && !p.new
  return (
    <>
      <tr className={cn('cursor-pointer hover:bg-muted/30 align-top', p.first && 'border-t border-border/50')} onClick={() => toggle(k)}>
        <td className="hidden sm:table-cell w-px py-1.5 pr-4 text-muted-foreground whitespace-nowrap">
          {p.first && <MachineName name={p.server} />}
        </td>
        <td className="w-full py-1.5 pr-3">
          <Opener open={open === k} onToggle={() => toggle(k)}>
            <span className="sm:hidden text-muted-foreground"><MachineName name={p.server} />:</span>
            <span className="font-mono sm:whitespace-nowrap break-all">{p.path}</span>
          </Opener>
          {p.note && <div className="pl-4 text-[12px] text-muted-foreground">{p.note}</div>}
          <Bar p={p} binary={binary} age={age} copy={copy} className="sm:hidden mt-1 ml-4 block" />
        </td>
        <td className="py-1.5 pr-3 text-right">
          <span className="flex items-center justify-end gap-2">
            <Bar p={p} binary={binary} age={age} copy={copy} className="hidden sm:block w-32" />
            <span className="w-[4.5rem] text-right tabular-nums whitespace-nowrap">{fmtSize(lineSize(p), binary)}</span>
          </span>
          <span className={cn('sm:hidden block text-[12px] tabular-nums whitespace-nowrap', quiet ? 'text-muted-foreground' : '')}>{change(p, binary)}</span>
        </td>
        <td className={cn(NUM, 'hidden sm:table-cell py-1.5', quiet && 'text-muted-foreground')}>{change(p, binary)}</td>
        {quotas && <td className={cn(NUM, 'py-1.5')}>{quota(p, binary)}</td>}
        <td className="hidden sm:table-cell py-1.5 text-right tabular-nums whitespace-nowrap">{p.scan ? shortDay(p.scan.newest) : '—'}</td>
      </tr>
      {open === k && (
        <tr>
          <td colSpan={6} className="pb-3 pt-1 pl-5">
            {saveFor && !copy && <PersonSave person={saveFor} p={p} binary={binary} />}
            <OwnerFolders binary={binary} url={folderUrl(p)} />
          </td>
        </tr>
      )}
    </>
  )
}

function PersonPaths({ person, binary, days, folderUrl, save = null }) {
  const [open, setOpen] = useState(null)
  const toggle = (k) => setOpen(open === k ? null : k)
  const sorted = sortLines(person.paths, days)
  const { lines, copies, empty, quotas, age } = sorted
  const cols = 5 + (quotas ? 1 : 0)
  const row = (p, copy) => (
    <PathRow key={`${p.server}:${p.path}`} p={p} binary={binary} quotas={quotas} age={age} copy={copy}
             open={open} toggle={toggle} folderUrl={folderUrl} saveFor={save} />
  )
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="text-muted-foreground">
            <tr>
              <th className="hidden sm:table-cell pb-1 pr-3 text-left font-medium">Where</th>
              <th className="pb-1 pr-3 text-left font-medium"><span className="sm:hidden">Where</span></th>
              <Head right help={`The bar is the line's size against your largest; its striped part is what hasn't changed in ${ageWords(age)}, in your folders there.`}>Used</Head>
              <th className="hidden sm:table-cell pb-1 pr-3 text-right font-medium whitespace-nowrap">{`${days}-day change`}</th>
              {quotas && <Head right>Quota</Head>}
              <th className="hidden sm:table-cell pb-1 text-right font-medium whitespace-nowrap">
                <span className="inline-flex items-center gap-1 justify-end">
                  Newest change<InfoTip label='What "Newest change" means'>The latest change to any file in your folders there.</InfoTip>
                </span>
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((p) => row(p, false))}
            {copies.length > 0 && (
              <tr className="border-t border-border/50">
                <td colSpan={cols} className="pt-3 pb-0.5 text-[12px] font-medium text-muted-foreground">
                  Copies (backups, replicas): not in the total
                </td>
              </tr>
            )}
            {copies.map((p) => row(p, true))}
          </tbody>
        </table>
      </div>
      <div className="space-y-0.5 text-[12px] text-muted-foreground">
        <p className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-4 rounded-sm bg-brand-500" aria-hidden="true" />{recentWords(age)}</span>
          <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-4 rounded-sm" style={OLD} aria-hidden="true" />{oldWords(age)}</span>
        </p>
        <p>
          {whenWords(sorted, days)}
          {empty.length > 0 && <> Nothing of yours on {empty.map((p) => `${p.server}:${p.path}`).join(', ')}.</>}
        </p>
      </div>
    </div>
  )
}

// My Activity: your own space on every server.
export function MyStorage() {
  const [days, setDays] = useState(30)
  const [binary, setBinary] = useBinary()
  const { data } = useApi(`/storage/me?days=${days}`)
  const me = data?.me
  // /me#your-storage (the Dashboard's storage rows): scrolled to once shown.
  const { hash } = useLocation()
  const [shown, setShown] = useState(false)
  useEffect(() => {
    if (!me || shown || hash !== '#your-storage') return
    setShown(true)
    requestAnimationFrame(() => document.getElementById('your-storage')?.scrollIntoView({ block: 'start' }))
  }, [me, shown, hash])
  const backups = data?.backups || []
  if (!me && !backups.length) return null
  if (!me) {
    return (
      <Section id="your-storage" title="Your storage" help="The backups made of your folders, and how the last one went.">
        <BackupLines backups={backups} binary={binary} />
      </Section>
    )
  }
  return (
    <Section id="your-storage" title="Your storage" days={days} setDays={setDays} extra={<Units binary={binary} setBinary={setBinary} />}
             help="Your space on each storage server NØMAÐ reads, at each one's latest reading: how it changed, how much of it hasn't been touched in a year, and your folders (click a line). Copies (backups, replicas) are listed but not counted.">
      <Total bytes={me.total_bytes} copies={me.copies_bytes} binary={binary} big />
      <BackupLines backups={backups} binary={binary} />
      <PersonPaths person={me} binary={binary} days={days}
                   folderUrl={(p) => `/storage/lab/folders?${q({ user_name: data.user, server: p.server, path: p.path })}`} />
    </Section>
  )
}

// Your storage (nomad 1.79.0): the backups another tool makes of your folders.
// 1.82.0: a row each, what it copies and its last run apart; a run that went
// wrong, late or unread keeps its whole sentence.
function BackupLines({ backups, binary }) {
  if (!backups?.length) return null
  return (
    <div>
      <p className="mb-1 text-xs font-medium text-muted-foreground">Backed up every night</p>
      <ul className="divide-y divide-border/50 rounded-md border border-border/60 text-sm">
        {backups.map((b) => {
          const line = personLine(b, binary)
          if (line.tone !== 'ok') {
            return (
              <li key={b.system} className={cn('flex items-start gap-2 px-3 py-1.5', line.tone === 'warn' ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground')}>
                {line.tone === 'warn' ? <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  : <span className="w-4 shrink-0" aria-hidden="true" />}
                <span>{line.text}</span>
              </li>
            )
          }
          const r = backupRow(b, binary)
          return (
            <li key={b.system} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-1.5">
              <Check className="h-4 w-4 shrink-0 self-center text-emerald-600 dark:text-emerald-400" aria-label="went well" />
              <MachineName name={r.system} className="font-medium" />
              <span className="basis-full sm:basis-auto pl-7 sm:pl-0 text-xs text-muted-foreground">
                {r.lead && `${r.lead} `}
                {r.covers.length ? r.covers.map((c, i) => (
                  <Fragment key={c}>{i ? (i === r.covers.length - 1 ? ' and ' : ', ') : ''}<span className="font-mono">{c}</span></Fragment>
                )) : r.what}
              </span>
              <span className="sm:ml-auto w-full sm:w-auto pl-7 sm:pl-0 text-xs text-muted-foreground">ran {r.last} · {r.did}</span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

// A total, and the same space on the other ruler in a few words (the why on hover).
function Total({ bytes, copies, binary, big }) {
  const other = otherRulerShort(bytes, binary)
  const why = otherRuler(bytes, binary)?.why
  return (
    <p className="text-sm flex flex-wrap items-baseline gap-x-1.5">
      <span className={cn('font-semibold', big ? 'text-2xl' : 'text-lg')}>{fmtSize(bytes, binary)}</span>
      <span className="text-muted-foreground">in all{copies ? `, and ${fmtSize(copies, binary)} in copies` : ''}</span>
      {other && <span className="text-xs text-muted-foreground" title={why}>· {other}</span>}
    </p>
  )
}

// One person's space on every server (fix 67): a member's details on My lab
// and Labs. Their folders open from each line, as on Storage.
export function PersonStorage({ user, days = 30 }) {
  const [binary, setBinary] = useBinary()
  const d = PERIODS.includes(days) ? days : 30
  const { data, loading, error } = useApi(`/storage/person?${q({ user_name: user, days: d })}`)
  if (loading && !data) return <Loading />
  if (error || data?.detail) return <p className="text-xs text-destructive">{data?.detail || error}</p>
  if (data?.available === false) return <p className="text-xs text-muted-foreground">{data.message}</p>
  if (data?.error) return <p className="text-xs text-muted-foreground">{data.error}</p>
  const person = data?.person
  if (!person) {
    return <p className="text-xs text-muted-foreground">No space of {user}'s on the storage servers NØMAÐ reads.</p>
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Total bytes={person.total_bytes} copies={person.copies_bytes} binary={binary} />
        <Units binary={binary} setBinary={setBinary} />
      </div>
      <PersonPaths person={person} binary={binary} days={d} save={user}
                   folderUrl={(p) => `/storage/lab/folders?${q({ user_name: user, server: p.server, path: p.path })}`} />
    </div>
  )
}

// My Lab > Storage: each member, and where their data is. Sortable by any
// column (biggest first to begin with); members with less than SMALL in all
// folded at the end (fix 68: João, a lab of 133 people); someone with no job
// in QUIET_DAYS marked, not hidden (data nobody uses is what to look at).
const SMALL = 1e9          // whichever units are shown: the same members fold either way
const QUIET_DAYS = 90
const STORAGE_SORT = { name: (m) => m.label || m.name, last_job: (m) => m.last_job || null }

function quiet(m, now = Date.now()) {
  if (!m.last_job) return true
  const t = new Date(String(m.last_job).replace(' ', 'T')).getTime()
  return Number.isFinite(t) && now - t > QUIET_DAYS * 86400000
}

function MemberRows({ people, binary, days, open, toggle }) {
  return people.map((m) => (
    <Fragment key={m.name}>
      <tr className="border-t border-border/50 cursor-pointer hover:bg-muted/30" onClick={() => toggle(m.name)}>
        <td className="py-1 pr-3 font-mono whitespace-nowrap">
          <Opener open={open === m.name} onToggle={() => toggle(m.name)}>{m.label}</Opener>
          {quiet(m) && (
            <span className="ml-2 font-sans text-[12px] text-amber-700 dark:text-amber-300"
                  title={m.last_job ? `Their latest job: ${fmtDay(m.last_job)}` : 'No job of theirs on any cluster NØMAÐ collects'}>
              no jobs in {QUIET_DAYS} days
            </span>
          )}
        </td>
        <td className={NUM}>{fmtSize(m.total_bytes, binary)}</td>
        <td className="py-1 pr-3 text-muted-foreground">
          {/* Where the data is: places holding nothing are left out here (they
              are in the member's lines when opened). */}
          {m.paths.filter((p) => !p.copy_of && !p.same_as && (p.used_bytes || 0) > 0).map((p, i) => (
            <span key={`${p.server}:${p.path}`}>
              {i ? ' · ' : ''}<MachineName name={p.server} />:{p.path} {fmtSize(p.used_bytes, binary)}
            </span>
          ))}
        </td>
        <td className={NUM}>{m.copies_bytes ? fmtSize(m.copies_bytes, binary) : '—'}</td>
        <td className="py-1 text-right tabular-nums whitespace-nowrap">{m.last_job ? fmtDay(m.last_job) : 'none'}</td>
      </tr>
      {open === m.name && (
        <tr>
          <td colSpan={5} className="pb-3 pt-1 pl-5">
            <PersonPaths person={m} binary={binary} days={days} save={m.name}
                         folderUrl={(p) => `/storage/lab/folders?${q({ user_name: m.name, server: p.server, path: p.path })}`} />
          </td>
        </tr>
      )}
    </Fragment>
  ))
}

export function LabStorage() {
  const w = useWords()
  const [days, setDays] = useState(30)
  const [binary, setBinary] = useBinary()
  const [open, setOpen] = useState(null)
  const [sort, setSort] = useState({ key: 'total_bytes', dir: 'desc' })
  const [showSmall, setShowSmall] = useState(false)
  const { data, loading, error } = useApi(`/storage/lab?days=${days}`)
  if (data?.staff || data?.available === false) return null
  const people = sortRows(data?.people || [], sort.key, sort.dir, STORAGE_SORT)
  const big = people.filter((m) => (m.total_bytes || 0) >= SMALL || (m.copies_bytes || 0) >= SMALL)
  const small = people.filter((m) => !big.includes(m))
  const smallBytes = small.reduce((n, m) => n + (m.total_bytes || 0), 0)
  const toggle = (name) => setOpen(open === name ? null : name)
  const sorting = { sort, onSort: (col, first) => setSort(nextSort(sort, col, first)), className: 'pb-1 pr-3 whitespace-nowrap' }
  return (
    <Section title="Members' storage" days={days} setDays={setDays} extra={<Units binary={binary} setBinary={setBinary} />}
             help={`Each member of your lab by ${w.username}: their space on each storage server NØMAÐ reads, the change, what hasn't been touched in a year, and their last job. Click a member for where it is (each line says when it was read), and a line for their folders. Copies (backups, replicas) are listed apart, not added to totals. Members with less than 1 GB in all (copies too) are listed at the end; someone with no job in 90 days is marked.`}>
      {loading && !data && <Loading />}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {data?.error && <p className="text-sm text-muted-foreground">{data.error}</p>}
      {data && !data.error && !people.length && (
        <p className="text-sm text-muted-foreground">None of your lab's members has space on the storage servers NØMAÐ reads.</p>
      )}
      {people.length > 0 && (
        <>
          <p className="text-xs text-muted-foreground">
            Totals at each server's latest reading; the change is over {days} days. Open a member for when each line was read.
          </p>
          {/* A lab of many: a box about 12 rows tall that scrolls inside (the page
              rules); with a member open, all of them. */}
          <ScrollBox label="Members' storage" rowRem={1.9} open={open != null}>
            <table className="w-full text-xs">
              <thead className="text-muted-foreground">
                <tr>
                  <SortTh col="name" first="asc" {...sorting}>{cap(w.username)}</SortTh>
                  <SortTh col="total_bytes" right {...sorting}
                          help="On every server, copies apart; a filesystem two paths share counted once.">Total</SortTh>
                  <Head>Where</Head>
                  <SortTh col="copies_bytes" right {...sorting}
                          help="On servers holding copies (backups, replicas): not in the total.">Copies</SortTh>
                  <SortTh col="last_job" right {...sorting} help="Their latest job on any cluster NØMAÐ collects.">Last job</SortTh>
                </tr>
              </thead>
              <tbody>
                <MemberRows people={big} binary={binary} days={days} open={open} toggle={toggle} />
                {small.length > 0 && (
                  <tr className="border-t border-border/50">
                    <td colSpan={5} className="py-1.5">
                      <button type="button" onClick={() => setShowSmall(!showSmall)} aria-expanded={showSmall}
                              className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
                        <ChevronRight className={cn('h-3 w-3 transition-transform', showSmall && 'rotate-90')} aria-hidden="true" />
                        {small.length} {small.length === 1 ? 'member' : 'members'} with less than {binary ? '1 GB (931 MiB)' : '1 GB'} each
                        {' '}({fmtSize(smallBytes, binary)} in all)
                      </button>
                    </td>
                  </tr>
                )}
                {showSmall && <MemberRows people={small} binary={binary} days={days} open={open} toggle={toggle} />}
              </tbody>
            </table>
          </ScrollBox>
        </>
      )}
    </Section>
  )
}

// My Lab > Storage, first (nomad 1.78.0): what could be cleaned up. The lab's
// data on shared storage unchanged for a year, whose it is (with those who
// have left, as the lab check says), whether NØMAÐ knows of a backup of it,
// and the room on the lab's own storage. Read only.
// My lab > Storage (nomad 1.94.0): the lab's data in shared places (the
// clusters, shared homes), place by place, with "Save to NAS…" for the PI and
// research assistants; and the lab's own storage devices, with their room and
// the copies landing on them: never offered for cleaning.
const COPY_PLACE = { all: 'all of it', some: 'some of it', none: 'no copy known' }

function MoveTo({ row, devices, copies, binary, onSaved, onClose, prefer, defaultMode = null }) {
  const dests = destinationsFor(row, copies?.copies, devices)
  const [values, setValues] = useState({})
  // How often each folder is copied (1.98.0): once, or every night; a folder not copied anywhere
  // yet starts as defaultMode says (1.99.0: once, for someone who has left)
  const [modes, setModes] = useState({})
  // Set aside (1.99.0): the folder being asked about, and what came of it
  const [aside, setAside] = useState(null)
  const [asideBusy, setAsideBusy] = useState(false)
  const [asideSaid, setAsideSaid] = useState(null)
  const [asideFailed, setAsideFailed] = useState(null)
  const [asideDone, setAsideDone] = useState({})
  // Opened from the plan (1.97.3): its suggested NAS set once the copies are known
  const [preset, setPreset] = useState(false)
  useEffect(() => {
    if (prefer && !preset && dests.length) {
      setValues(preferValues(folderRows(dests), prefer))
      setPreset(true)
    }
  }, [prefer, preset, dests.length])
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState(null)
  const [failed, setFailed] = useState(null)
  // Folders inside one of the line's folders (a copy set up deeper): their sizes from the scans
  const q = new URLSearchParams({ user_name: row.person, server: row.server, path: row.path }).toString()
  const { data: inside } = useApi(dests.some((x) => x.top) ? `/storage/lab/folders?${q}` : null)
  const sizeOf = (e) => entrySize(e, row, inside)
  if (copies == null) return <p className="py-2 text-xs text-muted-foreground"><Loader2 className="mr-1 inline h-3 w-3 animate-spin" aria-hidden="true" />Asking where it can go…</p>
  if (!dests.length) {
    return (
      <p className="py-2 text-xs text-muted-foreground">
        No copy is set up from <MachineName name={row.server} />:{row.path} to your lab's storage yet{prefer ? ` (NØMAÐ suggests ${prefer})` : ''}. Research computing staff can set one up.
        <button type="button" className="ml-2 text-brand-400 hover:underline" onClick={onClose}>Close</button>
      </p>
    )
  }
  const rows = folderRows(dests)
  const byKey = Object.fromEntries(dests.map((x) => [destKey(x), x]))
  const label = (k) => {
    const x = byKey[k]
    return x ? `${nasOf(x.copy)}${dests.filter((y) => nasOf(y.copy) === nasOf(x.copy)).length > 1 ? ` (${x.root})` : ''}` : k
  }
  const often = rows.some((r) => r.offers.some((o) => o.canOnce))
  if (!said && !often && rows.every((r) => r.offers.length === 1 && r.now.length)) {
    const nas = [...new Set(dests.map((x) => nasOf(x.copy)))]
    return (
      <p className="py-2 text-xs text-muted-foreground">
        {rows.length === 1 ? 'It is' : 'All of it is'} already on the nightly copy to {nas.join(' and ')}.
        <button type="button" className="ml-2 text-brand-400 hover:underline" onClick={onClose}>Close</button>
      </p>
    )
  }
  const covered = coveredBy(rows, values)
  const modeOf = (r) => modes[r.name] ?? (defaultMode === 'once' && !r.now.length ? 'once' : startMode(r))
  const modesNow = Object.fromEntries(rows.map((r) => [r.name, modeOf(r)]))
  // a folder set aside in this panel is no longer here to copy (its copy on the NAS stays)
  const toCopy = rows.filter((r) => !covered[r.name] && !asideDone[r.name])
  const changes = changesFor(toCopy, values, modesNow)
  const plan = planSaves(dests, changes)
  const going = goingTo(toCopy, values, sizeOf)
  const rooms = Object.entries(going).map(([nas, bytes]) => {
    const dev = (devices || []).find((x) => x.server === nas)
    return { nas, ...roomWords(bytes, dev?.available_bytes ?? null, (b) => fmtSize(b, binary), dev?.ratio ?? null) }
  })
  const switching = rows.some((r) => {
    const v = values[r.name]
    return v && v !== 'keep' && r.now.some((k) => k !== v)
  })
  const unpicked = plan.filter((p) => !p.copy.chose && Object.values(p.roots).some((c) => c.drop.length)).map((p) => nasOf(p.copy))
  const go = async () => {
    setBusy(true)
    setFailed(null)
    const missed = new Set()
    const done = []
    const bad = []
    let demo = false
    for (const p of plan) {
      try {
        const got = await choose({ site: p.copy.site, nas: p.copy.nas, lead: p.copy.lead, roots: withChanges(p.copy, p.roots, missed) })
        demo = demo || Boolean(got.demo)
        const n = Object.values(p.roots).reduce((k, c) => k + c.add.length, 0)
        const once = Object.values(p.roots).reduce((k, c) => k + (c.once?.length || 0), 0)
        if (n) done.push(`${n} folder${n === 1 ? '' : 's'} to ${nasOf(p.copy)}${once ? ` (${once === n ? (n === 1 ? 'once' : 'all once') : `${once} once`})` : ''}`)
        else if (once) done.push(`${once} folder${once === 1 ? '' : 's'} on ${nasOf(p.copy)} once`)
      } catch (e) {
        bad.push(`${nasOf(p.copy)}: ${e.message}`)
        for (const c of Object.values(p.roots)) for (const x of c.add) missed.add(x.name)   // they stay where they are
      }
    }
    if (done.length || !bad.length) {
      const at = [...new Set(plan.map((p) => p.copy.at).filter(Boolean))]
      const onceAny = plan.some((p) => Object.values(p.roots).some((c) => c.once?.length))
      setSaid(`Saved. ${at.length === 1 ? `Tonight's copy, at ${at[0]},` : "Tonight's copies"} take${at.length === 1 ? 's' : ''} ${done.join(' and ') || 'the change'}; ${done.length ? 'they stay' : 'everything stays'} on ${row.server} too.`
        + (onceAny ? ' A folder copied once is copied that night, then no longer updated: the NAS keeps it.' : '')
        + (switching ? ' A NAS a folder left keeps the copy it has, no longer updated.' : '')
        + (demo ? ' (The demo keeps it until you leave.)' : ''))
      onSaved?.()
      window.dispatchEvent(new Event('nomad:nas-copies'))
    }
    if (bad.length) setFailed(`${bad.join('; ')}. A folder that couldn't go to its new NAS stays where it was.`)
    setBusy(false)
  }
  const setAsideNow = async (r, o) => {
    setAsideBusy(true)
    setAsideFailed(null)
    try {
      const res = await fetch('/api/storage/lab/nas-copies/set-aside', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ site: o.site, nas: o.copyName, lead: o.lead, root: o.root, entry: o.id }),
      })
      const got = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof got.detail === 'string' ? got.detail : `HTTP ${res.status}`)
      const rec = got.record || {}
      setAsideSaid(`${r.name} is set aside: renamed, in the same place, to ${rec.as}. It can be put back until ${fmtDay(rec.empty_after)} (under Set aside, on My lab > Storage); after that it is emptied on ${row.server}. The copy on ${o.nas} stays.`
        + (got.email === 'sent' ? ` ${row.person} was emailed.` : ''))
      setAside(null)
      setAsideDone((d) => ({ ...d, [r.name]: rec.empty_after || true }))
      onSaved?.()
      window.dispatchEvent(new Event('nomad:set-aside'))
    } catch (e) {
      setAsideFailed(e.message)
    }
    setAsideBusy(false)
  }
  const asking = aside ? rows.find((x) => x.name === aside) : null
  const askingOffer = asking ? asideOffer(asking) : null
  return (
    <div className="space-y-2 rounded-md border border-border bg-muted/30 p-3 text-sm">
      <p>Where each of <span className="font-mono">{row.person}</span>'s folders on <MachineName name={row.server} />:{row.path} is copied{often ? ', and how often: every night, or once' : ' each night'}. They stay here too.
        {dests.some((x) => x.copy.as === 'assistant') ? " You choose for your PI." : ''}</p>
      {prefer && preset && !said && (
        <p className="text-xs text-muted-foreground">NØMAÐ's plan suggests {prefer}: each folder not going anywhere yet is set to go there. Change any before saving.</p>
      )}
      {repeatWords(row, binary) && (
        <p className="text-xs text-muted-foreground">{repeatWords(row, binary).words} {repeatWords(row, binary).share || ''} A copy to a NAS takes each of them in full.</p>
      )}
      <div className="max-h-80 overflow-y-auto">
        <table className="w-full text-xs">
          <thead className="text-muted-foreground"><tr><Head>Folder</Head><Head right>Size</Head><Head>Goes to</Head>
            {often && <Head help="Every night: the copy on the NAS is kept up to date. Once: that night's copy takes it, then it is no longer updated (the NAS keeps it, and nothing is removed here).">How often</Head>}</tr></thead>
          <tbody>
            {rows.map((r) => {
              const start = startValue(r)
              const v = values[r.name] ?? start
              const size = sizeOf(r.entry)
              const nowAt = r.now.length === 1 ? r.offers.find((o) => o.key === r.now[0]) : null
              const onceNow = nowAt?.once ? onceWords({ once: nowAt.once, once_done: nowAt.onceDone }, fmtDay) : ''
              const mode = modeOf(r)
              const lastCopy = nowAt?.copied
                ? (nowAt.copied.running ? `a copy to ${nowAt.nas} is going on`
                  : nowAt.copied.ok ? `copied whole to ${nowAt.nas}, ${fmtDay(nowAt.copied.at)}`
                    : `its last copy to ${nowAt.nas} isn't whole${nowAt.copied.unreadable ? ` (${nowAt.copied.unreadable} files it couldn't read)` : ''}`)
                : ''
              const setAsideTill = asideDone[r.name]
              const mayAside = !setAsideTill && asideOffer(r) && v === start && !covered[r.name]
              return (
                <tr key={r.name} className="border-t border-border/50">
                  <td className="py-1 pr-3">
                    <span className="font-mono">{r.name}</span>
                    {(onceNow || lastCopy) && <div className="text-[12px] text-muted-foreground">{[onceNow, lastCopy].filter(Boolean).join('; ')}</div>}
                    {mayAside && (
                      <button type="button" disabled={asideBusy || busy} onClick={() => { setAside(r.name); setAsideSaid(null); setAsideFailed(null) }}
                              className="mt-0.5 rounded border border-border px-1.5 text-[12px] text-muted-foreground hover:border-brand-500 hover:text-foreground">
                        Set aside…
                      </button>
                    )}
                  </td>
                  <td className={NUM}>{size > 0 ? fmtSize(size, binary) : ''}</td>
                  <td className="py-1">
                    {setAsideTill ? (
                      <span className="text-muted-foreground">set aside{typeof setAsideTill === 'string' ? `: it can be put back until ${fmtDay(setAsideTill)}` : ''}</span>
                    ) : covered[r.name] ? (
                      <span className="text-muted-foreground">with {r.name.split('/')[0]}, to {label(covered[r.name])}</span>
                    ) : (
                      <select aria-label={`Where ${r.name} goes`} value={v} disabled={busy || Boolean(said)}
                              onChange={(ev) => setValues({ ...values, [r.name]: ev.target.value })}
                              className="rounded border border-border bg-background px-1 py-0.5">
                        {!r.now.length && <option value="">Stays only here</option>}
                        {r.now.length > 1 && <option value="keep">{r.now.map(label).join(' and ')} (as now)</option>}
                        {r.offers.map((o) => (
                          <option key={o.key} value={o.key}>{label(o.key)}{r.now.includes(o.key) && r.now.length === 1 ? ' (as now)' : r.now.includes(o.key) ? ' only' : ''}</option>
                        ))}
                      </select>
                    )}
                  </td>
                  {often && (
                    <td className="py-1">
                      {!covered[r.name] && !setAsideTill && canOnce(r, v) && (
                        <select aria-label={`How often ${r.name} is copied`} value={mode} disabled={busy || Boolean(said)}
                                onChange={(ev) => setModes({ ...modes, [r.name]: ev.target.value })}
                                className="rounded border border-border bg-background px-1 py-0.5">
                          <option value="night">Every night</option>
                          <option value="once">Once</option>
                        </select>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {asking && askingOffer && (
        <div className="space-y-1.5 rounded-md border border-amber-500/40 bg-amber-500/5 p-2 text-xs" role="group" aria-label={`Set aside ${asking.name}`}>
          <p className="font-medium">Set aside {asking.name} on <MachineName name={row.server} />?</p>
          <p>Its copy on {askingOffer.nas} was whole on {fmtDay(askingOffer.copied.at)}. As you ask, NØMAÐ checks again that nothing in it changed since then: that can take a few minutes for a big folder.</p>
          <p>Set aside renames it, in the same place, to a hidden name. Nothing is removed now, and it can be put back as it was for {askingOffer.days} days. After that it is emptied on {row.server} for good; the copy on {askingOffer.nas} stays. <span className="font-mono">{row.person}</span> is emailed.</p>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" disabled={asideBusy} onClick={() => setAsideNow(asking, askingOffer)}
                    className="rounded-md border border-amber-500 px-2.5 py-1 font-medium text-amber-700 hover:bg-amber-500/10 disabled:opacity-50 dark:text-amber-300">
              {asideBusy ? 'Checking, then setting aside…' : 'Set aside'}
            </button>
            <button type="button" disabled={asideBusy} className="text-muted-foreground hover:text-foreground" onClick={() => setAside(null)}>Cancel</button>
          </div>
        </div>
      )}
      {asideSaid && <p className="text-xs text-emerald-600 dark:text-emerald-400" role="status">{asideSaid}</p>}
      {asideFailed && <p className="text-xs text-destructive" role="alert">Not set aside: {asideFailed}</p>}
      {rooms.map((x) => (
        <p key={x.nas} className={cn('text-xs', x.fits === false ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground')}>
          <MachineName name={x.nas} />: {x.words}
        </p>
      ))}
      {switching && !said && <p className="text-xs text-muted-foreground">A folder that switches NAS: the one it leaves keeps the copy it has, no longer updated.</p>}
      {unpicked.length > 0 && !said && (
        <p className="text-xs text-muted-foreground">
          {unpicked.join(' and ')}'s copy hasn't been picked yet, so everything goes there. Taking a folder off it saves its choice: from then on, new folders don't go there by themselves.
        </p>
      )}
      {!said && (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" disabled={busy || !plan.length || rooms.some((x) => x.fits === false)} onClick={go}
                  className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">
            {busy ? 'Saving…' : 'Copy tonight'}
          </button>
          <button type="button" className="text-sm text-muted-foreground hover:text-foreground" onClick={onClose}>Cancel</button>
        </div>
      )}
      {said && (
        <p className="text-sm text-emerald-600 dark:text-emerald-400" role="status">
          {said}
          <button type="button" className="ml-2 text-brand-400 hover:underline" onClick={onClose}>Close</button>
        </p>
      )}
      {failed && <p className="text-sm text-destructive" role="alert">Not saved: {failed}</p>}
    </div>
  )
}

function PersonLines({ rows, binary, canMove, devices, copies, askCopies, onSaved }) {
  const [moving, setMoving] = useState(null)
  return (
    <table className="w-full text-xs">
      <thead className="text-muted-foreground">
        <tr>
          <Head>Whose</Head>
          <Head right>Size</Head>
          <Head right help="Bytes in their folders whose last change is a year old or more, as the nightly scans see it: a file read but not changed still counts.">Unchanged a year</Head>
          <Head right help="The latest change to any file in their folders here.">Last change</Head>
          <Head right help="Their latest job on any cluster NØMAÐ collects.">Last job</Head>
          <Head right help="A backup NØMAÐ knows of, or the same files somewhere else.">Copy</Head>
          {canMove && <th className="py-1"><span className="sr-only">Save to NAS</span></th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const key = `${r.person}:${r.server}:${r.path}`
          const left = leftWords(r)
          const rep = repeatWords(r, binary)
          const copyWord = cellParts(r.backup, r.also_in, r.copied_folders, r.folders?.length || 0)[0]
          return (
            <Fragment key={key}>
              <tr className="border-t border-border/50 align-top">
                <td className="py-1 pr-3 whitespace-nowrap">
                  <span className="font-mono">{r.person}</span>
                  {left && <span className="ml-2 text-[12px] text-amber-700 dark:text-amber-300">{left}</span>}
                  {rep && <span className="ml-2 text-[12px] text-muted-foreground" title={rep.words}>{rep.short}</span>}
                </td>
                <td className={NUM}>{fmtSize(r.bytes, binary)}{!r.complete && <span className="text-muted-foreground" title="The scan hasn't finished all of it: at least this much."> +</span>}</td>
                <td className={NUM}>{r.unchanged_bytes > 0 ? fmtSize(r.unchanged_bytes, binary) : '—'}</td>
                <td className={NUM}>{fmtDay(r.last_change)}</td>
                <td className={NUM}>{r.last_job ? fmtDay(r.last_job) : 'none'}</td>
                <td className={cn('py-1 pr-3 text-right', r.backup && (r.backup.late || !r.backup.ok) ? 'text-amber-700 dark:text-amber-300' : 'text-muted-foreground')}
                    title={r.backup?.problem || undefined}>{copyWord}</td>
                {canMove && (
                  <td className="py-1 text-right">
                    <button type="button" className="whitespace-nowrap text-brand-400 hover:underline"
                            aria-expanded={moving === key} onClick={() => { setMoving(moving === key ? null : key); askCopies() }}>
                      Save to NAS…
                    </button>
                  </td>
                )}
              </tr>
              {moving === key && (
                <tr>
                  <td colSpan={canMove ? 7 : 6} className="pb-2">
                    <MoveTo row={r} devices={devices} copies={copies} binary={binary} onSaved={onSaved} onClose={() => setMoving(null)} />
                  </td>
                </tr>
              )}
            </Fragment>
          )
        })}
      </tbody>
    </table>
  )
}

function DeviceCard({ dev, rows, binary }) {
  const [open, setOpen] = useState(false)
  const w = deviceWords(dev, binary, fmtDay)
  const used = dev.total_bytes && dev.available_bytes != null ? Math.max(0, Math.min(1, 1 - dev.available_bytes / dev.total_bytes)) : null
  return (
    <div className="space-y-1 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold"><MachineName name={dev.server} /></h3>
        {w.room && <span className="text-xs text-muted-foreground">{w.room}</span>}
      </div>
      {used != null && (
        <div className="h-1.5 w-full overflow-hidden rounded bg-muted" role="img" aria-label={`${Math.round(used * 100)}% used`}>
          <div className="h-full bg-brand-500" style={{ width: `${used * 100}%` }} />
        </div>
      )}
      {w.held && <p className="text-xs">{w.held}</p>}
      {w.copies.map((c) => <p key={c} className="text-xs text-muted-foreground">{c}</p>)}
      {rows.length > 0 && (
        <div>
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
                  className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
            <ChevronRight className={cn('h-3 w-3 transition-transform', open && 'rotate-90')} aria-hidden="true" />
            What's on it: {rows.length} {rows.length === 1 ? 'line' : 'lines'}
          </button>
          {open && (
            <table className="mt-1 w-full text-xs">
              <thead className="text-muted-foreground"><tr><Head>Whose</Head><Head>Where</Head><Head right>Size</Head><Head right>Last change</Head></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.person}:${r.path}`} className="border-t border-border/50">
                    <td className="py-1 pr-3 font-mono">{r.person}</td>
                    <td className="py-1 pr-3 font-mono">{r.path}</td>
                    <td className={NUM}>{fmtSize(r.bytes, binary)}</td>
                    <td className={NUM}>{fmtDay(r.last_change)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}

export function LabCleanup() {
  const [binary, setBinary] = useBinary()
  const [openPlace, setOpenPlace] = useState(null)
  const [copies, setCopies] = useState(null)
  const [asked, setAsked] = useState(false)
  const { data, loading, error, refetch } = useApi('/storage/lab/cleanup')
  const askCopies = (again = false) => {
    if (asked && !again) return
    setAsked(true)
    fetch('/api/storage/lab/nas-copies').then((r) => r.json()).then(setCopies).catch(() => setCopies({ copies: [] }))
  }
  useEffect(() => {
    const again = () => { if (asked) askCopies(true) }
    window.addEventListener('nomad:nas-copies-picked', again)
    return () => window.removeEventListener('nomad:nas-copies-picked', again)
  })
  if (data?.staff || data?.available === false || (data && !data.error && !(data.labs || []).length)) return null
  const s = summary(data, binary)
  const places = placeTable(data)
  const devices = data?.devices || []
  const canMove = Boolean(data?.can_move)
  const ownRows = (data?.rows || []).filter((r) => r.own)
  return (
    <>
      {data?.plan && (
        <StoragePlan plan={data.plan}
                     page={{ rows: data.rows || [], devices, copies, binary, canMove, askCopies: () => askCopies(), onSaved: () => askCopies(true) }} />
      )}
      <Section title="Data in shared places" extra={<Units binary={binary} setBinary={setBinary} />}
               help="Your lab's data on the clusters and other shared storage, place by place, and how much of it hasn't changed in a year. Open a place for whose it is; Save to NAS… copies someone's folders to your lab's own storage, every night or once (they stay here too). Nothing here removes a file at once: Set aside renames a folder whose copy on your NAS is whole, and it is emptied only after 30 days.">
        {loading && !data && <Loading />}
        {error && <p className="text-sm text-destructive">{error}</p>}
        {data?.error && <p className="text-sm text-muted-foreground">{data.error}</p>}
        {s && (
          <div className="space-y-1 text-sm">
            {s.none && <p className="text-muted-foreground">{s.none}</p>}
            {s.lead && <p><span className="font-medium">{s.lead}</span> {s.copy}{s.repeats ? ` ${s.repeats}` : ''}{s.left ? ` ${s.left}` : ''}</p>}
          </div>
        )}
        {places.length > 0 && (
          <table className="w-full text-xs">
            <thead className="text-muted-foreground">
              <tr>
                <Head>Place</Head>
                <Head right>Your lab's data</Head>
                <Head right>Unchanged a year</Head>
                <Head right>People</Head>
                <Head right help="Whether NØMAÐ knows of a copy: a backup, or the same files somewhere else.">Copy</Head>
              </tr>
            </thead>
            <tbody>
              {places.map((p) => (
                <Fragment key={p.key}>
                  <tr className="cursor-pointer border-t border-border/50 hover:bg-muted/40" onClick={() => setOpenPlace(openPlace === p.key ? null : p.key)}>
                    <td className="py-1.5 pr-3">
                      <button type="button" aria-expanded={openPlace === p.key} className="inline-flex items-center gap-1 font-mono"
                              onClick={(e) => { e.stopPropagation(); setOpenPlace(openPlace === p.key ? null : p.key) }}>
                        <ChevronRight className={cn('h-3 w-3 transition-transform', openPlace === p.key && 'rotate-90')} aria-hidden="true" />
                        <MachineName name={p.server} />:{p.path}
                      </button>
                    </td>
                    <td className={NUM}>{fmtSize(p.bytes, binary)}</td>
                    <td className={NUM}>{p.unchanged_bytes > 0 ? fmtSize(p.unchanged_bytes, binary) : '—'}</td>
                    <td className={NUM}>{p.people}</td>
                    <td className={cn(NUM, p.copy === 'none' ? 'text-muted-foreground' : '')}>
                      {p.copy === 'some' ? `${fmtSize(p.copied, binary)} of it` : COPY_PLACE[p.copy]}
                    </td>
                  </tr>
                  {openPlace === p.key && (
                    <tr>
                      <td colSpan={5} className="pb-3 pl-5">
                        <PersonLines rows={p.rows} binary={binary} canMove={canMove} devices={devices} copies={copies}
                                     askCopies={() => askCopies()} onSaved={() => askCopies(true)} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
        {((data?.not_measured || []).length > 0 || data?.as_of) && (
          <details className="text-[12px] text-muted-foreground">
            <summary className="cursor-pointer">About these figures</summary>
            {data?.as_of && <p>From the storage scans, as of {fmtWhen(data.as_of)}. A file's age is its last change, not when it was last read.</p>}
            {(data?.not_measured || []).length > 0 && <p>Not measured: {data.not_measured.join('; ')}.</p>}
          </details>
        )}
      </Section>
      {data && !data.error && canMove && <SetAsideList binary={binary} />}
      {data && !data.error && canMove && <BringBack />}
      {data && !data.error && (
        <Section title="Your lab's storage"
                 help="The storage your lab keeps its data on for the long term: its room, what your lab's people hold there, and the copies that land on it each night. Never offered for cleaning.">
          {!devices.length && (
            <p className="text-sm text-muted-foreground">No storage of your lab's own is listed in NØMAÐ yet. Research computing staff can add your lab's NAS.</p>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            {devices.map((dev) => (
              <DeviceCard key={dev.server} dev={dev} rows={ownRows.filter((r) => r.server === dev.server)} binary={binary} />
            ))}
          </div>
        </Section>
      )}
    </>
  )
}

// My lab > Storage (1.97.0): what NØMAÐ suggests for the lab's storage,
// step by step: what it found, what to do by hand (with the commands, and
// where each runs), what each step changes, and how NØMAÐ reached it.
// Nothing here runs by itself.
const TONE = {
  safe: 'border-emerald-500/40 text-emerald-700 dark:text-emerald-300',
  adds: 'border-border text-muted-foreground',
  undo: 'border-sky-500/40 text-sky-700 dark:text-sky-300',
  final: 'border-destructive/60 text-destructive font-semibold',
  later: 'border-amber-500/50 text-amber-700 dark:text-amber-300',
}

function ChangeTag({ changes }) {
  if (!changes) return null
  return <span className={cn('ml-1 inline-block rounded border px-1.5 text-[11px]', TONE[changeTone(changes)])}>{changes}</span>
}

function StoragePlan({ plan, page }) {
  const [open, setOpen] = useState(null)
  const steps = plan.steps || []
  if (!steps.length && !plan.none && !plan.error) return null
  return (
    <Section title="A plan for your lab's storage"
             help="What NØMAÐ's own checks found, and what you or your research assistant can do about it, step by step, with how NØMAÐ reached it. Nothing here runs by itself: each step says what it changes.">
      {plan.error && <p className="text-sm text-muted-foreground">{plan.error}</p>}
      {plan.none && <p className="text-sm text-muted-foreground">{plan.none}</p>}
      {steps.length > 0 && (
        <>
          <p className="text-sm text-muted-foreground">
            {steps.length === 1 ? 'One step' : `${steps.length} steps`} NØMAÐ suggests from its own checks. Open one for what to do; nothing runs by itself.
          </p>
          {/* fixed columns: a step's details opening below don't move them */}
          <table className="w-full table-fixed text-xs">
            <colgroup><col /><col className="w-56" /><col className="w-64" /></colgroup>
            <thead className="text-muted-foreground">
              <tr>
                <Head>Step</Head>
                <Head right>Frees</Head>
                <Head right help="The most any of its parts changes: each part is tagged in the step.">What it changes</Head>
              </tr>
            </thead>
            <tbody>
              {steps.map((st) => {
                const row = planRow(st)
                const isOpen = open === st.id
                return (
                  <Fragment key={st.id}>
                    <tr className={cn('cursor-pointer border-t border-border/50 hover:bg-muted/40', isOpen && 'bg-muted/40')}
                        onClick={() => setOpen(isOpen ? null : st.id)}>
                      <td className="py-1.5 pr-3">
                        <button type="button" aria-expanded={isOpen} className="inline-flex items-start gap-1 text-left"
                                onClick={(e) => { e.stopPropagation(); setOpen(isOpen ? null : st.id) }}>
                          <ChevronRight className={cn('mt-0.5 h-3 w-3 shrink-0 transition-transform', isOpen && 'rotate-90')} aria-hidden="true" />
                          <span><span className="text-muted-foreground">{row.n}.</span> {row.short}</span>
                        </button>
                      </td>
                      <td className={NUM}>{row.gain}</td>
                      <td className="py-1.5 pl-3 text-right"><span className={cn('inline-block rounded border px-1.5 text-[11px]', TONE[row.tone])}>{row.change}</span></td>
                    </tr>
                    {isOpen && (
                      <tr>
                        <td colSpan={3} className="p-0">
                          <PlanDetail step={st} page={page} onClose={() => setOpen(null)} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </>
      )}
    </Section>
  )
}

// A room step's suggestions (1.97.3): each big folder, where NØMAÐ suggests
// it goes (and into which of the lab's places there), and Save to NAS… opened
// with that set, where the reader may have it copied.
function PlanSuggests({ step, page }) {
  const [moving, setMoving] = useState(null)
  const rows = page?.rows || []
  const lineOf = (x) => rows.find((r) => r.person === x.person && r.server === x.server && r.path === x.path)
  return (
    <div className="space-y-1">
      <h4 className="font-semibold">NØMAÐ suggests</h4>
      <table className="w-full text-xs">
        <thead className="text-muted-foreground">
          <tr><Head>Whose</Head><Head right>Size</Head><Head>Could be copied to</Head>{page?.canMove && <th className="py-1"><span className="sr-only">Save to NAS</span></th>}</tr>
        </thead>
        <tbody>
          {step.suggest.map((x) => {
            const key = `${x.person}:${x.server}:${x.path}`
            const line = lineOf(x)
            return (
              <Fragment key={key}>
                <tr className="border-t border-border/50 align-top">
                  <td className="py-1 pr-3 font-mono">{x.person}</td>
                  <td className={NUM}>{fmtSize(x.bytes, page?.binary)}</td>
                  <td className={cn('py-1 pr-3', x.nas ? '' : 'text-muted-foreground')}>
                    {x.words}{x.into && <span className="text-muted-foreground"> · into {x.into}</span>}
                  </td>
                  {page?.canMove && (
                    <td className="py-1 text-right">
                      {x.nas && line && (
                        <button type="button" className="whitespace-nowrap text-brand-400 hover:underline" aria-expanded={moving === key}
                                onClick={() => { setMoving(moving === key ? null : key); page.askCopies() }}>
                          Save to NAS…
                        </button>
                      )}
                    </td>
                  )}
                </tr>
                {moving === key && line && (
                  <tr>
                    <td colSpan={page?.canMove ? 4 : 3} className="pb-2">
                      <MoveTo row={line} devices={page.devices} copies={page.copies} binary={page.binary} prefer={x.nas}
                              onSaved={page.onSaved} onClose={() => setMoving(null)} />
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

const PLAN_TABS = [['todo', 'What to do'], ['found', 'What NØMAÐ found'], ['reached', 'How NØMAÐ reached this']]

// One step's details, opened under its row (as a job opens under its own):
// what it does in a sentence, then one part at a time.
function PlanDetail({ step, page, onClose }) {
  const [tab, setTab] = useState('todo')
  return (
    <InlineDetail className="text-xs">
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-1">
          <p className="text-sm font-semibold">{step.title}</p>
          <p>{step.summary}</p>
          <p className="text-muted-foreground">{step.risk}</p>
        </div>
        <button type="button" onClick={onClose} className="shrink-0 text-[12px] text-muted-foreground hover:text-foreground">Close</button>
      </div>
      {step.stale && (
        <p className="flex items-start gap-1 text-amber-700 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden="true" />{step.stale}
        </p>
      )}
      <div role="tablist" aria-label="This step" className="flex flex-wrap gap-1 border-b border-border">
        {PLAN_TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                  className={cn('-mb-px border-b-2 px-2 py-1 text-[12px]',
                                tab === key ? 'border-brand-500 font-medium text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground')}>
            {label}{key === 'todo' ? ` (${step.todo.length})` : ''}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        {tab === 'todo' && step.kind === 'room' && (step.suggest || []).length > 0 && (
          <PlanSuggests step={step} page={page} />
        )}
        {tab === 'todo' && (
          <ol className="list-decimal space-y-3 pl-4">
            {step.todo.map((t) => (
              <li key={t.title} className="space-y-1">
                <p><span className="font-medium">{t.title}</span><ChangeTag changes={t.changes} /></p>
                {t.where && <p className="text-muted-foreground">{t.where}</p>}
                {(t.commands || []).map((c) => <CommandLine key={c} text={c} />)}
                {t.note && <p className="text-muted-foreground">{t.note}</p>}
              </li>
            ))}
          </ol>
        )}
        {tab === 'found' && <ul className="list-disc space-y-1 pl-4">{step.found.map((f) => <li key={f}>{f}</li>)}</ul>}
        {tab === 'reached' && <ul className="list-disc space-y-1 pl-4 text-muted-foreground">{step.reached.map((r) => <li key={r}>{r}</li>)}</ul>}
      </div>
    </InlineDetail>
  )
}

// My lab > Storage (nomad 1.88.0): the folders a lab's NAS copies each night,
// picked by the PI. Each machine's gate says which copies are theirs to pick
// and lists the folders as them; a choice is written as them, there.
async function choose(body) {
  const res = await fetch('/api/storage/lab/nas-copies/choose', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`)
  return data
}

function NasCopy({ copy, onSaved }) {
  const start = picksOf(copy)
  const [picks, setPicks] = useState(start)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState(null)
  const [failed, setFailed] = useState(null)
  const changed = !samePicks(picks, start)
  const save = async () => {
    setBusy(true)
    setFailed(null)
    try {
      const got = await choose({ site: copy.site, nas: copy.nas, lead: copy.lead, roots: picks })
      setSaid(savedWords(picks, copy.at, got.demo))
      onSaved?.()
    } catch (e) {
      setFailed(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-3 rounded-md border border-border p-3">
      <div>
        <h3 className="text-sm font-semibold">
          <MachineName name={nasOf(copy)} /> copies from <MachineName name={copy.site} />{copy.at ? ` every night at ${copy.at}` : ''}
        </h3>
        <p className={cn('text-sm', changed ? 'text-amber-600 dark:text-amber-400' : 'text-muted-foreground')} aria-live="polite">
          {statusWords(copy, picks, changed)}
        </p>
        {copy.people && (
          <p className="text-xs text-muted-foreground">Only your lab's people's folders are listed here: the others on {copy.site} are not yours to copy.</p>
        )}
        {copy.as === 'assistant' && (
          <p className="text-xs text-muted-foreground">You choose for your PI here. Your PI's own folders aren't listed, and stay as your PI chose.</p>
        )}
      </div>
      {(copy.roots || []).map((r) => {
        const p = picks[r.root] || { files: false, folders: [] }
        const on = new Set(p.folders)
        return (
          <div key={r.root} className="space-y-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="font-mono text-xs">{r.root}</h4>
              {!r.error && (r.folders || []).length > 1 && (
                <div className="flex gap-2 text-xs">
                  <button type="button" className="text-brand-400 hover:underline" onClick={() => setPicks(allOf(picks, r, true))}>Tick all</button>
                  <button type="button" className="text-brand-400 hover:underline" onClick={() => setPicks(allOf(picks, r, false))}>Untick all</button>
                </div>
              )}
            </div>
            {r.error && <p className="text-xs text-destructive">Its folders couldn't be listed: {r.error}</p>}
            {!r.error && r.has_files && (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={p.files} onChange={(e) => setPicks(toggled(picks, r.root, '@files', e.target.checked))} />
                The loose files at the top of {r.root} (not in a folder)
              </label>
            )}
            {!r.error && !(r.folders || []).length && <p className="text-xs text-muted-foreground">No folders in it.</p>}
            {!r.error && (r.folders || []).length > 0 && (
              <table className="w-full text-sm">
                <caption className="sr-only">The folders of {r.root}: tick those to copy</caption>
                <thead>
                  <tr className="text-left text-xs text-muted-foreground">
                    <th className="w-8 py-1"><span className="sr-only">Copy</span></th>
                    <th className="py-1 pr-3">Folder</th>
                    <th className="py-1 pr-3">Whose</th>
                    <th className="py-1">Last copied</th>
                  </tr>
                </thead>
                <tbody>
                  {r.folders.map((f) => (
                    <tr key={f.id} className="border-t border-border/40">
                      <td className="py-1">
                        <input type="checkbox" aria-label={`Copy ${f.name}`} checked={on.has(f.id)}
                               onChange={(e) => setPicks(toggled(picks, r.root, f.id, e.target.checked))} />
                      </td>
                      <td className="py-1 pr-3 font-mono text-xs">{f.name}</td>
                      <td className="py-1 pr-3">{f.owner}</td>
                      <td className={cn('py-1 text-xs', f.last && !f.last.ok ? 'text-destructive' : 'text-muted-foreground')}>
                        {lastWords(f.last, fmtWhen)}
                        {f.once && on.has(f.id) && <div className="text-muted-foreground">{onceWords(f, fmtDay)}</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {r.more && <p className="text-xs text-muted-foreground">Only the first folders are listed here.</p>}
          </div>
        )
      })}
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" disabled={!changed || busy} onClick={save}
                className="rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">
          {busy ? 'Saving…' : 'Save'}
        </button>
        {changed && !busy && (
          <button type="button" className="text-sm text-muted-foreground hover:text-foreground" onClick={() => setPicks(start)}>
            Undo changes
          </button>
        )}
        <span className="text-xs text-muted-foreground">Chosen: {pickedWords(picks)}</span>
      </div>
      {said && !changed && <p className="text-sm text-emerald-600 dark:text-emerald-400" role="status">{said}</p>}
      {failed && <p className="text-sm text-destructive" role="alert">Not saved: {failed}</p>}
    </div>
  )
}

export function LabNasCopies() {
  const { data, loading, error, refetch } = useApi('/storage/lab/nas-copies')
  useEffect(() => {
    const again = () => refetch()
    window.addEventListener('nomad:nas-copies', again)
    return () => window.removeEventListener('nomad:nas-copies', again)
  }, [refetch])
  if (data?.staff || data?.read_only || (data && !error && !(data.copies || []).length && !(data.problems || []).length)) return null
  return (
    <Section title="Copied to your NAS"
             help="Your lab's NAS can copy folders every night from where your lab keeps its data. You pick which ones. A copy keeps each person's files as theirs, and never deletes anything on the NAS: what is removed here stays there. Your choice is kept on that machine, as you.">
      {loading && !data && <Loading />}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {(data?.copies || []).map((c) => (
        // keyed by what is chosen too: a choice saved elsewhere (Save to NAS...) shows here as saved
        <NasCopy key={`${c.site}|${c.nas}|${JSON.stringify(picksOf(c))}`} copy={c} onSaved={() => { refetch(); window.dispatchEvent(new Event('nomad:nas-copies-picked')) }} />
      ))}
      {(data?.problems || []).length > 0 && (
        <p className="text-[12px] text-muted-foreground">{notReached(data.problems)}</p>
      )}
    </Section>
  )
}

// Diagnostics > Storage (nomad 1.79.0): the backups another tool makes, night
// by night: whom a run started, who has a result, what was copied, who has a
// problem or left no result (staff only: it names people).
export function BackupNights() {
  const [binary, setBinary] = useBinary()
  const [open, setOpen] = useState(null)
  const { data, loading, error } = useApi('/diagnostics/storage-use/backups?days=14')
  if (!data || data.available === false || (!data.error && !(data.systems || []).length)) {
    return loading || error ? null : null
  }
  const bySystem = {}
  for (const n of data.nights || []) (bySystem[n.system] ||= []).push(n)
  return (
    <Section title="Backups" extra={<Units binary={binary} setBinary={setBinary} />}
             help="Each backup NØMAÐ reads the results of: a nightly copy another tool makes (to S3, say), and a lab's NAS copying the lab's folders from a cluster. Each night: whom it started, who has a result, what was copied, and who had a problem or left no result.">
      {data.error && <p className="text-sm text-muted-foreground">{data.error}</p>}
      {(data.systems || []).map((sys) => {
        const nights = bySystem[sys.name] || []
        return (
          <div key={sys.name} className="space-y-1">
            <p className="text-sm">
              <span className="font-medium">{sys.name}</span>
              <span className="text-muted-foreground">
                {sys.covers?.length ? ` copies ${sys.covers.join(', ')}` : ''}{sys.place ? ` on ${sys.place}` : ''}.
              </span>
            </p>
            {!nights.length && <p className="text-xs text-muted-foreground">No results in the last 14 nights.</p>}
            <ul className="text-xs divide-y divide-border/50">
              {nights.map((n) => {
                const key = `${sys.name}:${n.night}`
                const more = (n.problems?.length || 0) + (n.missing?.length || 0)
                return (
                  <li key={key} className="py-1">
                    <button type="button" disabled={!more} onClick={() => setOpen(open === key ? null : key)} aria-expanded={open === key}
                            className="flex w-full items-start gap-2 text-left">
                      {more ? <ChevronRight className={cn('mt-0.5 h-3 w-3 shrink-0 transition-transform', open === key && 'rotate-90')} aria-hidden="true" />
                            : <span className="w-3 shrink-0" />}
                      <span className="w-28 shrink-0 tabular-nums">{nightLabel(n.night)}</span>
                      {/* A night worth a look: an amber mark, the words plain (the page rules). */}
                      <span>
                        {nightTone(n) === 'warn' && <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-amber-500 align-middle" aria-label="worth a look" />}
                        {nightWords(n, binary)}
                      </span>
                    </button>
                    {open === key && (
                      <ul className="mt-1 ml-32 space-y-0.5 text-muted-foreground">
                        {(n.problems || []).map((p) => (p.user === '*'
                          ? <li key="p:*">{p.problem}</li>
                          : <li key={`p:${p.user}`}><span className="font-mono">{p.user}</span>: {p.problem}</li>))}
                        {(n.missing || []).map((u) => <li key={`m:${u}`}><span className="font-mono">{u}</span>: started, no result</li>)}
                      </ul>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}
    </Section>
  )
}

// The same folders in more than one place (nomad 1.90.0): My storage (your
// own places), My lab > Storage (the places your lab's people own) and
// Diagnostics > Storage (every one, with whose). From the nightly scans; the
// API decides who sees which places. Read only: nothing is moved or deleted.
const COPIES_SHOWN = 10
const COPIES_HELP = 'From the nightly scans of each storage server. Two folders hold the same files when every file has the same name and size in each, whatever the folders are called and however much disk each takes (their contents are not compared); where a server was last measured by an older NØMAÐ, the same disk space to the byte and number of files stands in. One person’s folders with the same name and close in size are maybe an older copy. Folders under 1 GB are not matched. Among each person’s own places: a copy on a server set up as another one’s backup is its backup, as intended, and is not counted; so is one copy of a folder kept on a server that has no backup of its own (a cluster’s scratch, say); of the others, one is kept (the one changed last) and the space the rest take is what could be freed. The same files in two people’s folders are each their own, and not counted. Nothing is moved or deleted here: the folders’ owners decide.'

// Check it yourself (nomad 1.93.0): commands that check a match as you, on
// a machine you log in to, reading only.
function CommandLine({ text }) {
  const [copied, setCopied] = useState(false)
  const onCopy = () => {
    navigator.clipboard?.writeText(text)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <div className="flex items-start gap-2">
      <pre className="flex-1 overflow-x-auto rounded bg-muted/40 px-2 py-1 font-mono text-[11px] whitespace-pre-wrap break-all">{text}</pre>
      <button type="button" onClick={onCopy} className="mt-1 inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
        {copied ? <Check className="h-3 w-3" aria-hidden="true" /> : <Copy className="h-3 w-3" aria-hidden="true" />}
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

const CHECK_HELP = 'Each command runs as you, on a machine you log in to, and only reads. The first kind lists the folder’s files with their sizes, as NØMAÐ’s nightly scan does, and prints a number for the list: the same number as NØMAÐ’s means the same names and sizes. If it says Permission denied, some files are left out and the number differs: you can’t read all of that folder. A file added, removed or resized since the last nightly scan makes it differ too. Where one machine sees two of the places, two more compare them there: their names and sizes, quickly, or every byte (slow: it reads both folders whole).'

function CheckYourself({ g }) {
  const [open, setOpen] = useState(false)
  if (!g.places.some((p) => p.check)) return null
  return (
    <div className="mt-1">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
              className="inline-flex items-center gap-1 underline underline-offset-2 hover:text-foreground">
        Check it yourself
      </button>
      <InfoTip label="How Check it yourself works">{CHECK_HELP}</InfoTip>
      {open && (
        <div className="mt-1 space-y-2">
          {g.places.map((p) => (
            <div key={`c:${p.server}:${p.where}`} className="space-y-0.5">
              <p>
                <MachineName name={p.server} className="font-medium" /> <span className="font-mono break-all">{p.where}</span>
                <span className="text-muted-foreground"> · {seenWords(p.check)} · {fingerprintWords(p.check)}</span>
              </p>
              {p.check?.command && <CommandLine text={p.check.command} />}
            </div>
          ))}
          {g.together && (
            <div className="space-y-0.5">
              <p>On <span className="font-medium">{g.together.machine}</span>, both are there: their names and sizes side by side (in bash)</p>
              <CommandLine text={g.together.names_command} />
              <p className="text-muted-foreground">or every byte (slow: it reads both whole)</p>
              <CommandLine text={g.together.bytes_command} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function CopyGroups({ data, binary, names }) {
  const [open, setOpen] = useState(null)
  const [all, setAll] = useState(false)
  const groups = data?.groups || []
  const shown = all ? groups : groups.slice(0, COPIES_SHOWN)
  const more = moreWords(data, shown.length)
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-border/50 text-sm">
        {shown.map((g, i) => {
          const key = `${i}:${g.places.map((p) => `${p.server}:${p.where}`).join('|')}`
          const isOpen = open === key
          return (
            <li key={key} className="py-1.5">
              <button type="button" onClick={() => setOpen(isOpen ? null : key)} aria-expanded={isOpen}
                      className="flex w-full items-start gap-2 text-left">
                <ChevronRight className={cn('mt-1 h-3 w-3 shrink-0 transition-transform', isOpen && 'rotate-90')} aria-hidden="true" />
                <span>
                  {groupWords(g, binary)}
                  {names && (g.owners || []).length > 0 && (
                    <span className="text-muted-foreground"> · <span className="font-mono">{g.owners.join(', ')}</span></span>
                  )}
                </span>
              </button>
              {isOpen && (
                <div className="mt-1 ml-5 space-y-1 text-xs">
                  <p className="text-muted-foreground">{kindWords(g)}</p>
                  <ul className="space-y-1">
                    {g.places.map((p) => (
                      <li key={`${p.server}:${p.where}`} className="flex flex-wrap items-baseline gap-x-2">
                        <MachineName name={p.server} className="font-medium" />
                        <span className="font-mono break-all">{p.where}</span>
                        {names && p.owner && <span className="font-mono text-muted-foreground">{p.owner}</span>}
                        <span className="text-muted-foreground">{placeWords(p, g, fmtDay, binary)}</span>
                      </li>
                    ))}
                  </ul>
                  <CheckYourself g={g} />
                </div>
              )}
            </li>
          )
        })}
      </ul>
      {(more || all) && (
        <p className="text-xs text-muted-foreground">
          {!all && more}
          {groups.length > COPIES_SHOWN && (
            <button type="button" onClick={() => setAll(!all)} className="ml-2 underline underline-offset-2 hover:text-foreground">
              {all ? 'Show fewer' : 'Show all listed'}
            </button>
          )}
        </p>
      )}
    </div>
  )
}

function CopiesPanel({ url, whose, names, children }) {
  const [binary, setBinary] = useBinary()
  const { data } = useApi(url)
  if (!data || data.staff || data.available === false) return null
  if (!data.error && !data.totals?.groups) return null
  return (
    <Section title="In more than one place" help={COPIES_HELP} extra={<Units binary={binary} setBinary={setBinary} />}>
      {data.error && <p className="text-sm text-muted-foreground">{data.error}</p>}
      {data.totals && <p className="text-sm">{summaryWords(data, whose, binary)}</p>}
      {children?.(data, binary)}
      <CopyGroups data={data} binary={binary} names={names} />
    </Section>
  )
}

export function MyCopies() {
  return <CopiesPanel url="/storage/me/copies" whose="me" names={false} />
}

export function LabCopies() {
  return <CopiesPanel url="/storage/lab/copies" whose="lab" names />
}

export function StaffCopies() {
  return (
    <CopiesPanel url="/diagnostics/storage-use/copies" whose="all" names>
      {(data, binary) => (data.by_owner || []).length > 0 && (
        <p className="text-xs text-muted-foreground">
          Most space in more copies:{' '}
          {data.by_owner.slice(0, 8).map((r, i) => (
            <Fragment key={r.owner}>
              {i > 0 && ', '}
              <span className="font-mono">{r.owner}</span> {fmtSize(r.extra_bytes, binary)}
            </Fragment>
          ))}
        </p>
      )}
    </CopiesPanel>
  )
}

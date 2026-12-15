import { Fragment, useState, useEffect, useCallback, useRef } from 'react'
import { NavLink } from 'react-router-dom'
import {
  SquareTerminal, Play, Square, Loader2, CheckCircle2, XCircle, Ban, Download,
  AlertTriangle, History, Server, Network, FileText,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { InlineDetail, reveal, useWide } from '@/hooks/useWide'
import { InfoTip } from '@/components/common/InfoTip'
import { actionHelp } from '@/lib/actionHelp'
import { completeFrom } from '@/lib/complete'
import { TabChoices, useTabComplete } from '@/components/TabComplete'

// What Tab finishes in an action's field (1.81.1), by the field's name: a node,
// a person, a lab, a site. Each list read once, from what the Console has.
const lists = new Map()
function listOf(key, url, pick) {
  if (!lists.has(key)) {
    lists.set(key, fetch(url).then((r) => (r.ok ? r.json() : {})).then(pick).catch(() => { lists.delete(key); return [] }))
  }
  return lists.get(key)
}
function namesFor(p, sites) {
  if (p.name === 'node') return () => listOf('nodes', '/api/nodes/', (d) => (d.clusters || []).flatMap((c) => (c.nodes || []).map((n) => n.name)))
  if (p.name === 'netid' || p.name === 'person') return () => listOf('people', '/api/edu/trajectory', (d) => (d.users || []).map((u) => u.user_name))
  if (p.name === 'lab') return () => listOf('labs', '/api/v1/lab/accounts/labs', (d) => (d.labs || []).flatMap((l) => [l.key, l.label, ...(l.pis || [])]))
  if (p.name === 'site') return () => sites || []
  return null
}

function NameParam({ common, names }) {
  const box = useRef(null)
  const tab = useTabComplete(async (t) => completeFrom(await names(), t), (v) => common.onChange({ target: { value: v } }))
  return (
    <>
      <input ref={box} type="text" maxLength={64} spellCheck={false} autoComplete="off" {...common}
             onChange={(e) => { common.onChange(e); tab.clear() }} onKeyDown={tab.onKeyDown}
 />
      <TabChoices tab={tab} input={box} className="mt-1" />
    </>
  )
}

// nomad commands on the hub and its sites, from nomad's own catalog
// (nomad 1.9.0+). Nothing here is a command line: an action is picked, its
// parameters filled in; nomad checks them, and a site's agent checks them
// again. Output is shown as text, never as HTML. Actions that change
// something (draining a node, resuming it: nomad 1.31) are on the node they
// change (Nodes, click a node), with a look first; not listed here (fix 85).

const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }

const STATUS = {
  running: { label: 'Running', Icon: Loader2, spin: true, cls: 'text-brand-400' },
  cancelling: { label: 'Stopping', Icon: Loader2, spin: true, cls: 'text-amber-400' },
  done: { label: 'Done', Icon: CheckCircle2, cls: 'text-emerald-400' },
  failed: { label: 'Failed', Icon: XCircle, cls: 'text-red-400' },
  cancelled: { label: 'Cancelled', Icon: Ban, cls: 'text-muted-foreground' },
  refused: { label: 'Refused', Icon: AlertTriangle, cls: 'text-amber-400' },
}

const active = (s) => s === 'running' || s === 'cancelling'
const whereName = (site) => site || 'hub'

function StatusBadge({ status }) {
  const s = STATUS[status] || STATUS.failed
  return (
    <span className={cn('inline-flex items-center gap-1 text-xs font-medium', s.cls)}>
      <s.Icon className={cn('h-3.5 w-3.5', s.spin && 'animate-spin')} /> {s.label}
    </span>
  )
}

function seconds(v) {
  if (v === null || v === undefined) return ''
  return v < 60 ? `${v.toFixed(1)} s` : `${Math.floor(v / 60)} min ${Math.round(v % 60)} s`
}

function ParamInput({ p, value, onChange, sites }) {
  const common = {
    id: `param-${p.name}`, value: value ?? '', style: inputStyle,
    className: 'w-full mt-1 rounded-md border border-border px-3 py-2 text-sm',
    onChange: (e) => onChange(e.target.value),
  }
  if (p.kind === 'int') {
    return <input type="number" min={p.min} max={p.max} step="1" placeholder={p.default ?? ''} {...common} />
  }
  if (p.kind === 'date') return <input type="date" {...common} />
  if (p.kind === 'choice' || p.kind === 'site') {
    const options = p.kind === 'site' ? sites : p.choices
    return (
      <select {...common}>
        <option value="">{p.required ? 'choose…' : 'any'}</option>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    )
  }
  const names = namesFor(p, sites)
  if (names) return <NameParam common={common} names={names} />
  return <input type="text" maxLength={64} spellCheck={false} autoComplete="off" {...common} />
}

function ActionForm({ action, targets, onStarted }) {
  // The hub can run an action that doesn't read the combined database even
  // where there is none (older nomad doesn't say: then the database decides).
  const hubOk = targets.hub || action.hub_db === false
  const canHub = action.where.includes('hub') && hubOk
  const siteList = action.where.includes('site') ? targets.sites : []
  const [where, setWhere] = useState(canHub ? null : siteList[0] ?? null)
  const [values, setValues] = useState({})
  const [error, setError] = useState(null)
  const [starting, setStarting] = useState(false)

  const run = async () => {
    setStarting(true); setError(null)
    const params = {}
    for (const p of action.params) {
      const v = values[p.name]
      if (v !== undefined && v !== '') params[p.name] = p.kind === 'int' ? Number(v) : v
    }
    try {
      const res = await fetch('/api/actions/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: action.name, params, site: where }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(typeof data.detail === 'string' ? data.detail : `Refused (HTTP ${res.status}).`)
      } else {
        onStarted(data.run)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setStarting(false)
    }
  }

  const noPlace = !canHub && siteList.length === 0
  return (
    <div className="rounded-lg border border-border bg-card p-4 space-y-4">
      <div>
        <h2 className="flex items-center gap-1 text-sm font-semibold">
          {action.title}
          {actionHelp(action.name) && (
            <InfoTip label={`What "${action.title}" shows`}>{actionHelp(action.name)}</InfoTip>
          )}
        </h2>
        <p className="text-xs text-muted-foreground mt-0.5">{action.help}</p>
      </div>

      <div>
        <div className="text-xs text-muted-foreground mb-1.5">Where</div>
        <div className="flex flex-wrap gap-1.5">
          {action.where.includes('hub') && (
            <button onClick={() => setWhere(null)} disabled={!hubOk}
              title={hubOk ? 'The hub, where this Console runs' : 'This host has no combined database'}
              className={cn('flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs border transition-colors',
                where === null && canHub ? 'border-brand-500 bg-brand-500/10 text-foreground'
                  : 'border-border text-muted-foreground hover:border-brand-500',
                !hubOk && 'opacity-40 cursor-not-allowed')}>
              <Network className="h-3 w-3" /> hub
            </button>
          )}
          {siteList.map((s) => (
            <button key={s} onClick={() => setWhere(s)}
              className={cn('flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs border transition-colors',
                where === s ? 'border-brand-500 bg-brand-500/10 text-foreground'
                  : 'border-border text-muted-foreground hover:border-brand-500')}>
              <Server className="h-3 w-3" /> {s}
            </button>
          ))}
        </div>
        {noPlace && <p className="text-xs text-amber-400 mt-1.5">Nowhere to run this from this Console.</p>}
      </div>

      {action.params.length > 0 && (
        <div className="grid sm:grid-cols-2 gap-3">
          {action.params.map((p) => (
            <div key={p.name}>
              <label htmlFor={`param-${p.name}`} className="text-xs text-muted-foreground">
                {p.help}{p.required ? '' : ' (optional)'}
                {p.kind === 'int' && p.min !== undefined ? ` · ${p.min}–${p.max}` : ''}
              </label>
              <ParamInput p={p} value={values[p.name]} sites={targets.sites}
                onChange={(v) => setValues((old) => ({ ...old, [p.name]: v }))} />
            </div>
          ))}
        </div>
      )}

      <ul className="text-xs text-muted-foreground space-y-0.5">
        {action.files && <li>Writes a report you can download when it ends.</li>}
        {action.timeout > 300 && <li>Can take several minutes.</li>}
        {action.names && <li>Its output can name people or groups.</li>}
        {action.where.includes('site') && <li>On a site, the output arrives when the action ends.</li>}
      </ul>

      {error && <div className="text-xs text-red-400">{error}</div>}
      <button onClick={run} disabled={starting || noPlace}
        className="flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium bg-brand-500 text-white hover:bg-brand-600 disabled:opacity-50">
        {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
        Run on {whereName(where)}
      </button>
    </div>
  )
}

async function download(name) {
  const res = await fetch(`/api/actions/files/${encodeURIComponent(name)}`)
  if (!res.ok) return
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function RunOutput({ run, onCancel }) {
  return (
    <div className="rounded-lg border border-border bg-card overflow-hidden">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 border-b border-border bg-muted/40">
        <span className="text-sm font-medium">{run.title}</span>
        <span className="text-xs text-muted-foreground">on {whereName(run.site)}</span>
        <StatusBadge status={run.status} />
        <span className="text-xs text-muted-foreground">{seconds(run.seconds)}</span>
        {run.exit_code !== null && run.exit_code !== undefined && !active(run.status) && (
          <span className="text-xs text-muted-foreground">exit {run.exit_code}</span>
        )}
        {run.nomad_version && (
          <span className="text-xs text-muted-foreground">nomad {run.nomad_version}{run.host ? ` on ${run.host}` : ''}</span>
        )}
        {run.status === 'running' && (
          <button onClick={() => onCancel(run.id)}
            className="ml-auto flex items-center gap-1 px-2 py-1 rounded-md text-xs border border-border hover:border-red-500 hover:text-red-400">
            <Square className="h-3 w-3" /> Stop
          </button>
        )}
      </div>
      {run.error && <div className="px-4 pt-3 text-xs text-red-400">{run.error}</div>}
      <pre className="p-4 text-xs font-mono whitespace-pre overflow-auto max-h-[32rem]" style={{ color: 'hsl(var(--foreground))' }}>
        {run.output || (active(run.status)
          ? (run.site ? 'Waiting for the site: its output arrives when the action ends.' : 'Waiting for output…')
          : (run.error ? '' : 'No output.'))}
      </pre>
      {run.errors && run.status !== 'done' && (
        <details className="px-4 pb-3">
          <summary className="text-xs text-muted-foreground cursor-pointer">What the command wrote to its error stream</summary>
          <pre className="mt-2 text-xs font-mono whitespace-pre-wrap max-h-60 overflow-auto text-muted-foreground">{run.errors}</pre>
        </details>
      )}
      {run.output_dropped && (
        <div className="px-4 pb-3 text-xs text-muted-foreground">The output of older runs isn&apos;t kept.</div>
      )}
      {(run.truncated || run.timed_out) && (
        <div className="px-4 pb-3 text-xs text-amber-400">
          {run.timed_out ? 'Stopped at its time limit. ' : ''}{run.truncated ? 'Output cut at 1 MB.' : ''}
        </div>
      )}
      {run.files?.length > 0 && (
        <div className="px-4 pb-4 flex flex-wrap gap-2">
          {run.files.map((f) => (
            <button key={f} onClick={() => download(f)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs border border-border hover:border-brand-500">
              <Download className="h-3.5 w-3.5" /> {f}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export function ActionsPage() {
  const [info, setInfo] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [selected, setSelected] = useState(null)
  const [runs, setRuns] = useState([])
  const [currentId, setCurrentId] = useState(null)
  const [current, setCurrent] = useState(null)
  const timer = useRef(null)
  const wide = useWide()
  // A run picked from Recent runs, at the bottom: on a phone its output, near
  // the top, is scrolled to once it is drawn.
  const outWanted = useRef(false)
  const outEl = useRef(null)
  const outRef = (el) => {
    outEl.current = el
    if (el && outWanted.current) { outWanted.current = false; if (!wide) reveal(el) }
  }
  const showRun = (id) => {
    if (current?.id === id) { if (!wide) reveal(outEl.current) } else outWanted.current = true
    setCurrentId(id)
  }

  useEffect(() => {
    fetch('/api/actions')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setInfo)
      .catch((e) => setLoadError(e.message))
  }, [])

  const loadRuns = useCallback(() => {
    fetch('/api/actions/runs').then((r) => (r.ok ? r.json() : null)).then((d) => d && setRuns(d.runs || []))
      .catch(() => {})
  }, [])
  useEffect(() => {
    loadRuns()
    const t = setInterval(loadRuns, 5000)
    return () => clearInterval(t)
  }, [loadRuns])

  useEffect(() => {
    clearTimeout(timer.current)
    if (!currentId) return undefined
    let stop = false
    const poll = async () => {
      try {
        const res = await fetch(`/api/actions/runs/${currentId}`)
        if (stop) return
        if (res.ok) {
          const { run } = await res.json()
          if (stop) return
          setCurrent(run)
          if (active(run.status)) {
            timer.current = setTimeout(poll, 1000)
          } else {
            loadRuns()
          }
        } else if (res.status === 404) {
          setCurrent(null)                    // forgotten: the Console restarted
        } else {
          timer.current = setTimeout(poll, 3000)
        }
      } catch {
        if (!stop) timer.current = setTimeout(poll, 3000)
      }
    }
    poll()
    return () => { stop = true; clearTimeout(timer.current) }
  }, [currentId, loadRuns])

  // The run keeps being polled while it stops ("Stopping", then "Cancelled").
  const cancel = (id) => fetch(`/api/actions/runs/${id}/cancel`, { method: 'POST' }).catch(() => {})

  const listed = (info?.catalog || []).filter((a) => a.read_only !== false)
  const changing = (info?.catalog || []).some((a) => a.read_only === false)
  const action = listed.find((a) => a.name === selected)
  const output = current && (
    <div key={current.id} ref={outRef} className="scroll-mt-2"><RunOutput run={current} onCancel={cancel} /></div>
  )
  const form = action && (
    <ActionForm key={action.name} action={action} targets={info.targets}
      onStarted={(run) => { setCurrent(run); setCurrentId(run.id); loadRuns() }} />
  )
  // On a phone the picked action's form opens under it. Tapping it again
  // leaves it open: closing it would lose what was typed.
  const pick = (name, e) => {
    setSelected(name)
    if (!wide) reveal(e.currentTarget)
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <SquareTerminal className="h-6 w-6 text-brand-500" />
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Actions</h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            nomad commands on the hub and its sites, from nomad&apos;s own list, with checked parameters: never a
            command line. Every run is in the <NavLink to="/activity" className="underline">Audit log</NavLink>.
          </p>
        </div>
        {info?.nomad_version && (
          <span className="ml-auto text-xs text-muted-foreground">nomad {info.nomad_version}</span>
        )}
      </div>

      {loadError && <div className="text-sm text-destructive">Could not load the actions: {loadError}</div>}
      {!info && !loadError && (
        <div className="flex items-center text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading…</div>
      )}
      {info && !info.available && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-4 text-sm">{info.reason}</div>
      )}
      {info?.note && <div className="text-xs text-amber-400">{info.note}</div>}

      {info?.available && (
        <div className="grid lg:grid-cols-3 gap-4 items-start">
          <div className="rounded-lg border border-border bg-card divide-y divide-border">
            {listed.map((a) => (
              <Fragment key={a.name}>
              {/* The (i) sits beside the row's button, not in it (fix 53). */}
              <div className={cn('flex items-center transition-colors',
                  selected === a.name ? 'bg-brand-500/10' : 'hover:bg-muted/40')}>
              <button onClick={(e) => pick(a.name, e)} aria-expanded={wide ? undefined : selected === a.name}
                className="flex-1 min-w-0 text-left pl-4 pr-2 py-2.5 scroll-mt-2">
                <div className="flex items-center gap-2">
                  {a.files ? <FileText className="h-3.5 w-3.5 shrink-0 text-brand-500" /> : <Play className="h-3.5 w-3.5 shrink-0 text-brand-500" />}
                  <span className="text-sm">{a.title}</span>
                  <span className="ml-auto text-[12px] text-muted-foreground whitespace-nowrap">
                    {a.where.map((w) => (w === 'hub' ? 'hub' : 'sites')).join(' · ')}
                  </span>
                </div>
              </button>
              <span className="pr-3 w-7 flex justify-center">
                {actionHelp(a.name) && <InfoTip label={`What "${a.title}" shows`}>{actionHelp(a.name)}</InfoTip>}
              </span>
              </div>
              {!wide && selected === a.name && <InlineDetail>{form}{output}</InlineDetail>}
              </Fragment>
            ))}
          </div>

          {(wide || !action) && (
          <div className="lg:col-span-2 space-y-4">
            {action
              ? form
              : (
                <div className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
                  Choose an action. Sites: {info.targets.sites.length ? info.targets.sites.join(', ') : 'none'}
                  {info.targets.hub ? '; this Console is on the hub.' : '.'}
                  {changing && (
                    <div className="mt-2 text-xs">
                      To drain a node or resume it: <NavLink to="/nodes" className="underline">Nodes</NavLink>, then
                      click the node.
                    </div>
                  )}
                </div>
              )}
            {output}
          </div>
          )}
        </div>
      )}

      {runs.length > 0 && (
        <div className="rounded-lg border border-border bg-card">
          <div className="flex items-center gap-2 px-4 py-2.5 border-b border-border">
            <History className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm font-medium">Recent runs</span>
            <span className="text-xs text-muted-foreground">since the Console last started</span>
          </div>
          <table className="w-full text-xs">
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} onClick={() => showRun(r.id)}
                  className={cn('border-b border-border last:border-0 cursor-pointer hover:bg-muted/40',
                    currentId === r.id && 'bg-brand-500/5')}>
                  <td className="px-4 py-2 text-muted-foreground whitespace-nowrap">{r.started.replace('T', ' ')}</td>
                  <td className="px-2 py-2">{r.title}</td>
                  <td className="px-2 py-2 text-muted-foreground">{whereName(r.site)}</td>
                  <td className="px-2 py-2 text-muted-foreground">{r.user}</td>
                  <td className="px-2 py-2"><StatusBadge status={r.status} /></td>
                  <td className="px-4 py-2 text-right text-muted-foreground">{seconds(r.seconds)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

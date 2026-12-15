// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Me > Submit a job (fix 75): a job script of yours on a cluster, sized by
// nomad from your past runs, your own values where you want them, then sent
// as you -- as `nomad submit` there would. Run it again (?site=S&again=JOB)
// sizes a job of yours that ran and sends it again. Your jobs there now, with
// Cancel. Everything goes through the cluster's nomad-gate as the signed-in
// person (POST /api/submit/ask); a cluster without one gets the command to paste.
// Fix 76 (nomad 1.25.1): what is sent is the very script text shown here (its
// sha256 goes with it, and nomad sends its own copy of it); a folder others
// can change is said, not refused; a job's details (Slurm's view, its steps,
// the end of its output) open from its row. Fix 78 (nomad 1.25.3): where both
// the hub ([[hub.sites]] edit = true) and the cluster (its gate's serve --edit)
// let scripts be saved from here, Edit the script (ScriptEditor). Fix 79
// (nomad 1.25.4): Where it starts soonest -- the partitions in the site's
// order, each with Slurm's own estimate (nothing submitted) and the usual
// wait; one click puts one in Yours, and "Fastest start" does it by itself.
// Fix 80: those rows fastest first (lib/where.js); viewing as someone, the
// page says why it shows nothing of theirs. Fix 81 (nomad 1.26.0): no script
// yet? Make one: a program the site has a template for, its version (the
// cluster's own modules), an input of yours; the script is shown, editable,
// and saved beside the input as a new file (MakeScript). Fix 91 (nomad 1.35.0):
// New folder (a folder of yours, made as you); steps 2 and 3 shown greyed
// until there is a script, so the whole way is on one page; and, making a
// script, Start from an example: a practice kit ready at the cluster copied,
// as you, into a new folder in the one open, its input chosen, and its script
// made with the kit's own small size (it says it is a practice run).
// Fix 148 (nomad 1.67.0): a lab machine as well as a cluster, where the hub
// lets you ([console.machine_runs]): no Slurm, no queue -- a script of yours
// started there now, as you, on cores of its own at the lowest priority, with
// the cores, memory and time you give (its #SBATCH lines the first values);
// your jobs there below, with the end of their output and Stop.
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Send, Loader2, AlertTriangle, Folder, FileText, ArrowUp, RefreshCw, CheckCircle2, Copy, ChevronRight,
  ChevronDown, Info, Timer, FolderPlus, FlaskConical,
} from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import { viewingAs, currentUser, isStaff } from '@/lib/session'
import { jobLink, stateWord } from '@/lib/jobs'
import { fastestFirst } from '@/lib/where'
import { freeName } from '@/lib/names'
import {
  copyBase, copyCommand, exampleFolder, folderNameProblem, kitForMake, kitSize, kitsFor, licenceTone, paragraphs, startsIn,
} from '@/lib/practice'
import { InfoTip } from '@/components/common/InfoTip'
import { ScriptEditor } from '@/components/ScriptEditor'
import { askGate, detailText, CHANGED, LOST, JOB } from '@/lib/gate'
import { PracticeLook } from '@/components/PracticeLook'
import { askFor, missing } from '@/lib/accounts'
import { useTeam } from '@/hooks/useMenu'
import { fmtSize } from '@/lib/storage'
import { binaryNow } from '@/lib/units'
import { MachineRunsThere } from '@/components/MachineRuns'
import { TabChoices, useTabComplete } from '@/components/TabComplete'
import { completeFrom, completePath } from '@/lib/complete'
import { typedPath } from '@/lib/upload'
import { firstValues, machineWords, problems as runProblems } from '@/lib/machineRuns'

const LABELS = { partition: 'Partition', cpus: 'CPUs', mem: 'Memory', time: 'Time limit', gpus: 'GPUs' }
const FIELDS = ['cpus', 'mem', 'time', 'gpus', 'partition']
const HINTS = { cpus: 'e.g. 8', mem: 'e.g. 12G', time: 'e.g. 4:00:00', gpus: 'e.g. 1', partition: 'e.g. basic' }
// What each value may be: the gate's own rules (nomad.submit.gate), checked here first.
const RULES = {
  cpus: [/^\d{1,4}$/, (v) => Number(v) >= 1 && Number(v) <= 4096, 'a whole number, 1 to 4096'],
  gpus: [/^\d{1,2}$/, (v) => Number(v) <= 64, 'a whole number, 0 to 64'],
  mem: [/^\d{1,7}(\.\d{1,3})?[KMGTkmgt]?$/, () => true, 'a size like 12G or 500M'],
  time: [/^(\d{1,3}-)?\d{1,4}(:\d{1,2}){0,2}$/, () => true, 'a time like 4:00:00 or 1-12:00:00'],
  partition: [/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/, () => true, "a partition's name"],
}
const parent = (p) => (p === '/' ? '/' : p.replace(/\/+$/, '').replace(/\/[^/]*$/, '') || '/')
const join = (d, n) => (d.endsWith('/') ? d + n : `${d}/${n}`)
// A file's size in the person's units (fix 136: these were counted in 1024s and called KB and MB).
const size = (b) => fmtSize(b, binaryNow())

function Problem({ children }) {
  return (
    <p className="flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" aria-hidden="true" /> <span>{children}</span>
    </p>
  )
}

function Note({ children }) {
  return (
    <p className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" /> <span>{children}</span>
    </p>
  )
}

function Waiting({ what, seconds }) {
  return (
    <p className="flex items-center gap-2 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> {what}{seconds ? ` (${seconds} s)` : ''}…
    </p>
  )
}

function Step({ n, title, children, right, muted }) {
  return (
    <section aria-disabled={muted || undefined}
             className={cn('space-y-3 rounded-lg border border-border bg-card p-4', muted && 'opacity-50')}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold"><span className="mr-2 text-muted-foreground">{n}</span>{title}</h2>
        {right && <div className="ml-auto">{right}</div>}
      </div>
      {children}
    </section>
  )
}

// The folder you pick a script in, as you see it on the cluster.
// accept (fix 81): which files may be picked, and the word shown on them (else: your job scripts);
// marker: a folder holding this file may be picked as a whole (onPickFolder);
// missing (fix 86): what to say when nothing in the folder open can be picked.
// canMkdir (fix 91): New folder, made as you in the one open (where editing is on);
// onList: told what the folder open holds, once read.
function Picker({ site, start, onPick, picked, onEdit, editing, accept, marker, onPickFolder, missing, canMkdir, onList }) {
  const [dir, setDir] = useState(start)
  const [typed, setTyped] = useState(start)
  const [list, setList] = useState(null)
  const [busy, setBusy] = useState(false)
  const [naming, setNaming] = useState(null)     // New folder: the name typed (null: not making one)
  const [making, setMaking] = useState(false)
  const [madeErr, setMadeErr] = useState(null)
  const [reread, setReread] = useState(0)
  useEffect(() => { setDir(start); setTyped(start) }, [start])
  useEffect(() => {
    if (!dir) return
    let gone = false
    setBusy(true)
    askGate({ site, op: 'ls', dir }).then((a) => {
      if (gone) return
      setList(a); setBusy(false)
      onList?.(a)
    })
    return () => { gone = true }
  }, [site, dir, reread])                        // eslint-disable-line react-hooks/exhaustive-deps
  const go = (d) => { setDir(d); setTyped(d); setNaming(null); setMadeErr(null) }
  // Tab finishes a folder's name (1.81.1); a typed path is from /, from ~ (your
  // home there) or from the folder open.
  const box = useRef(null)
  const tab = useTabComplete((t) => completePath(t, dir, start, (d) => askGate({ site, op: 'ls', dir: d })), setTyped)
  const names = list?.ok ? list.entries.map((e) => e.name) : []
  const nameProblem = naming == null ? '' : folderNameProblem(naming.trim(), names)
  const mkdir = async () => {
    if (making || nameProblem || !list?.ok) return
    setMaking(true); setMadeErr(null)
    const a = await askGate({ site, op: 'mkdir', dir: join(list.dir, naming.trim()) })
    setMaking(false)
    if (a.ok) { setNaming(null); go(a.dir) } else setMadeErr(a.error)
  }
  return (
    <div className="space-y-2">
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); tab.clear(); const t = typedPath(typed, dir, start); if (t) go(t) }}>
        <button type="button" onClick={() => go(parent(dir))} disabled={dir === '/'}
                className="rounded-md border border-border px-2 py-1.5 text-sm hover:bg-accent disabled:opacity-40" title="Up one folder">
          <ArrowUp className="h-4 w-4" aria-hidden="true" /><span className="sr-only">Up one folder</span>
        </button>
        <input ref={box} value={typed} onChange={(e) => { setTyped(e.target.value); tab.clear() }} onKeyDown={tab.onKeyDown}
               aria-label="Folder (Tab finishes a folder's name)" spellCheck={false} autoCapitalize="off" autoCorrect="off" autoComplete="off"
               className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1.5 font-mono text-sm" />
        <button type="submit" className="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">Open</button>
        {canMkdir && (
          <button type="button" onClick={() => { setNaming(naming == null ? '' : null); setMadeErr(null) }}
                  disabled={!list?.ok || busy} aria-expanded={naming != null}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-40">
            <FolderPlus className="h-4 w-4" aria-hidden="true" /> New folder
          </button>
        )}
        <TabChoices tab={tab} folders input={box} />
      </form>
      {canMkdir && naming != null && list?.ok && (
        <form className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2 text-sm"
              onSubmit={(e) => { e.preventDefault(); mkdir() }}>
          <span className="text-muted-foreground">A new folder in <span className="font-mono">{list.dir}</span>:</span>
          <input autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} aria-label="The new folder's name"
                 placeholder="its name" maxLength={64}
                 className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1 font-mono text-sm" />
          <button type="submit" disabled={making || !!nameProblem}
                  className="rounded-md bg-brand-500 px-3 py-1 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
            {making ? 'Making it…' : 'Make it'}
          </button>
          <button type="button" onClick={() => { setNaming(null); setMadeErr(null) }} className="text-xs text-muted-foreground hover:underline">Cancel</button>
          {naming.trim() && nameProblem && <span className="basis-full text-xs text-red-400">{nameProblem}</span>}
        </form>
      )}
      {madeErr && <Problem>The folder wasn&apos;t made: {madeErr}</Problem>}
      {busy && <Waiting what="Reading the folder" />}
      {!busy && list && !list.ok && <Problem>{list.error}</Problem>}
      {!busy && list?.ok && missing && !(marker && onPickFolder
        ? list.entries.some((e) => e.kind === 'file' && e.name === marker)
        : accept && list.entries.some((e) => e.kind === 'file' && accept(e))) && (
        <p className="text-xs text-muted-foreground">{missing}</p>
      )}
      {!busy && list?.ok && marker && onPickFolder && list.entries.some((e) => e.kind === 'file' && e.name === marker) && (
        <button type="button" onClick={() => onPickFolder(list.dir)}
                className={cn('inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm hover:bg-muted/40',
                  picked === list.dir ? 'border-emerald-500/60 bg-emerald-500/10' : 'border-border')}>
          <Folder className="h-4 w-4 text-brand-400" aria-hidden="true" />
          {picked === list.dir ? 'This folder is the input' : <>Use this folder: it holds <span className="font-mono">{marker}</span></>}
        </button>
      )}
      {!busy && list?.ok && (
        <ul className="max-h-80 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {!list.entries.length && <li className="px-3 py-2 text-sm text-muted-foreground">Nothing here (hidden files aren't listed).</li>}
          {list.entries.map((e) => {
            const path = join(list.dir, e.name)
            const tag = accept ? accept(e) : (e.kind === 'file' && e.script && e.mine ? 'job script' : null)
            const pick = e.kind === 'file' && !!tag
            // a text file of yours to edit (fix 79): only where editing is on for this cluster
            const edit = !accept && !pick && e.kind === 'file' && e.text && e.mine && !!onEdit
            const live = e.kind === 'folder' || pick || edit
            return (
              <li key={e.name}>
                <button type="button" disabled={!live}
                        onClick={() => (e.kind === 'folder' ? go(path) : pick ? onPick(path) : onEdit(path))}
                        className={cn('flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm',
                          live ? 'hover:bg-muted/40' : 'cursor-default text-muted-foreground',
                          (picked === path || editing === path) && 'bg-brand-500/10')}>
                  {e.kind === 'folder' ? <Folder className="h-4 w-4 shrink-0 text-brand-400" aria-hidden="true" />
                    : <FileText className={cn('h-4 w-4 shrink-0', (pick || edit) ? 'text-foreground' : 'opacity-40')} aria-hidden="true" />}
                  <span className="min-w-0 truncate font-mono">{e.name}</span>
                  {pick && <span className="rounded bg-emerald-500/15 px-1.5 text-xs text-emerald-400">{tag}</span>}
                  {edit && <span className="rounded bg-sky-500/15 px-1.5 text-xs text-sky-400">text: edit</span>}
                  {e.kind === 'file' && <span className="ml-auto shrink-0 text-xs text-muted-foreground">{size(e.size)}</span>}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {list?.more && <p className="text-xs text-muted-foreground">Only the first 500 shown: type a folder further down.</p>}
      {!busy && list && !list.ok && (
        <button type="button" onClick={() => setReread((n) => n + 1)} className="text-xs text-brand-400 hover:underline">Read it again</button>
      )}
    </div>
  )
}

// Start from an example (fix 91, nomad 1.35.0): the practice kits ready at the cluster for this program.
// One is copied, as you, into a new folder in the one open below; the page then makes its script.
function Examples({ site, kits, where, canCopy, practice, onCopied }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(null)        // the kit being copied
  const [err, setErr] = useState(null)
  const copy = async (k, dest) => {
    if (busy) return
    setBusy(k.name); setErr(null)
    const a = await askGate({ site, op: 'practice', kit: k.name, dir: dest })
    setBusy(null)
    if (a.ok) onCopied(k, a)
    else setErr(a.error)
  }
  return (
    <div className="rounded-md border border-border">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/40">
        {open ? <ChevronDown className="h-4 w-4" aria-hidden="true" /> : <ChevronRight className="h-4 w-4" aria-hidden="true" />}
        <FlaskConical className="h-4 w-4 text-brand-400" aria-hidden="true" />
        <span className="font-medium">No input yet? Start from an example</span>
        <span className="text-xs text-muted-foreground">{kits.length} practice run{kits.length === 1 ? '' : 's'}</span>
      </button>
      {open && (
        <div className="space-y-3 border-t border-border p-3">
          <Note>{kits[0]?.practice || 'A practice run shows how a job runs and what it writes; its results mean nothing for research.'}</Note>
          <ul className="space-y-3">
            {kits.map((k) => {
              // beside a copy just made, not in it; a name the folder open doesn't have (the gate refuses one it has)
              const base = where?.ok ? copyBase(where.dir, practice?.folder) : null
              const dest = base ? exampleFolder(base, k.name, base === where.dir ? where.names : []) : null
              const copied = practice?.kit.name === k.name
              return (
                <li key={k.name} className={cn('space-y-1.5 rounded-md border p-3', copied ? 'border-emerald-500/40' : 'border-border')}>
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="text-sm font-medium">{k.title}</span>
                    <span className={cn('rounded border px-1.5 text-xs', licenceTone(k.licence))}>{k.licence_text}</span>
                    <span className="text-xs text-muted-foreground">{kitSize(k)}</span>
                  </div>
                  {k.licence_note && k.licence !== 'open' && <p className="text-xs text-amber-400">{k.licence_note}</p>}
                  <details className="text-xs text-muted-foreground">
                    <summary className="cursor-pointer">What it does</summary>
                    {paragraphs(k.about).map((x) => <p key={x.slice(0, 40)} className="mt-1">{x}</p>)}
                    {(k.look || []).length > 0 && (
                      <ul className="mt-1 list-disc pl-5">
                        {k.look.map((x) => <li key={x.file + x.what}><span className="font-mono">{x.file}</span>: {x.what}</li>)}
                      </ul>
                    )}
                  </details>
                  {k.recorded_text && <p className="text-xs text-muted-foreground">{k.recorded_text}</p>}
                  {copied ? (
                    <p className="flex items-center gap-1.5 text-xs text-emerald-400">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> Copied to <span className="font-mono">{practice.folder}</span>: its input is chosen below.
                    </p>
                  ) : canCopy ? (
                    <button type="button" onClick={() => copy(k, dest)} disabled={!dest || !!busy}
                            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1 text-sm hover:bg-muted/40 disabled:opacity-50">
                      {busy === k.name ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Folder className="h-4 w-4 text-brand-400" aria-hidden="true" />}
                      {dest ? <>Copy it into <span className="font-mono">{dest}</span></> : 'Open a folder below first'}
                    </button>
                  ) : (
                    <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      Copying from here needs saving files from here, which isn&apos;t on for {site}. There, type
                      <span className="font-mono text-foreground">{copyCommand(k, dest)}</span>
                      <button type="button" onClick={() => navigator.clipboard?.writeText(copyCommand(k, dest))}
                              className="inline-flex items-center gap-1 text-brand-400 hover:underline">
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" /> Copy
                      </button>
                    </p>
                  )}
                </li>
              )
            })}
          </ul>
          {err && <Problem>The example wasn&apos;t copied: {err}. Open another folder below, or make a new one, and copy it there.</Problem>}
        </div>
      )}
    </div>
  )
}

// No script yet? Make one (fix 81, nomad 1.26.0): the site's templates ([[submit.templates]] on the
// hub), a version from the cluster's own modules, an input of yours; the text from the hub (nothing
// read or written on the cluster), shown in full, editable, saved beside the input as a new file.
function MakeScript({ site, home, canSave, onSaved }) {
  const w = useWords()
  const { data, loading, error } = useApi(`/submit/templates?site=${encodeURIComponent(site)}`)
  const programs = useMemo(() => data?.programs || [], [data])
  const [program, setProgram] = useState('')
  const [module, setModule] = useState('')
  const [input, setInput] = useState('')
  const [choose, setChoose] = useState({})       // fix 82: {option: its choice's number, from 1}; none: the first
  const [made, setMade] = useState(null)
  const [there, setThere] = useState(null)        // the input's folder: what is in it already
  // fix 91: the practice kits ready there (the gate's kits), the folder open below, and a copy made
  const [kits, setKits] = useState(null)
  const [where, setWhere] = useState(null)        // {ok, dir, names}
  const [practice, setPractice] = useState(null)  // {kit, folder, input}
  const [startAt, setStartAt] = useState(home)
  useEffect(() => {
    setKits(null)
    let gone = false
    askGate({ site, op: 'kits' }).then((a) => { if (!gone) setKits(a) })
    return () => { gone = true }
  }, [site])
  const prog = programs.find((p) => p.program === program)
  const options = prog?.options || []
  const chosen = JSON.stringify(choose)
  const ours = kits?.ok ? kitsFor(kits.kits, program) : []
  const practiceOn = Boolean(practice && input === practice.input)
  useEffect(() => {
    setModule(prog?.choose || ''); setInput(''); setChoose({}); setMade(null); setPractice(null); setStartAt(home)
  }, [program])                                   // eslint-disable-line react-hooks/exhaustive-deps
  const programNow = useRef(program)
  programNow.current = program
  const copied = (k, a) => {
    // copied for a program no longer the one chosen (the answer came late): the copy stays, nothing is chosen
    if (String(k.program).toLowerCase() !== String(programNow.current).toLowerCase()) return
    setPractice({ kit: k, folder: a.folder, input: a.input })
    setChoose({ ...(k.choose || {}) })
    setStartAt(a.folder)
    setInput(a.input)
  }
  useEffect(() => {
    setMade(null)
    setThere(null)
    if (!prog || !module || !input) return undefined
    let gone = false
    setMade({ busy: true })
    fetch('/api/submit/make', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Nomad-Reads': '1' },
      body: JSON.stringify({ site, program, module, input, ...(Object.keys(choose).length ? { choose } : {}),
                             ...(practiceOn ? { practice: kitForMake(practice.kit) } : {}) }),
    }).then(async (res) => {
      const d = await res.json().catch(() => ({}))
      if (gone) return
      if (!res.ok) { setMade({ error: detailText(d.detail, res.status) }); return }
      setMade(d)
      const folder = d.path.replace(/\/[^/]*$/, '') || '/'
      // what is in that folder already: a name for the script not taken, and outputs it would write over
      askGate({ site, op: 'ls', dir: folder }).then((a) => {
        if (gone) return
        const names = new Set(a.ok ? a.entries.map((e) => e.name) : [])
        names.partial = !a.ok || Boolean(a.more)          // not all of it seen: said
        setThere(names)
      })
    }).catch(() => { if (!gone) setMade({ error: 'the Console could not be reached' }) })
    return () => { gone = true }
  }, [site, program, module, input, chosen, practiceOn])        // eslint-disable-line react-hooks/exhaustive-deps
  if (loading && !data) return <Waiting what="Asking which programs this cluster has templates for" />
  if (error) return <Problem>The templates could not be read ({error}).</Problem>
  if (data && !data.available) return <Note>{data.why}</Note>
  const accept = prog?.inputs?.length
    ? (e) => (e.kind === 'file' && e.mine && prog.inputs.some((x) => e.name.toLowerCase().endsWith(x.toLowerCase())) ? 'input' : null)
    : () => null
  const name = made?.path ? made.path.split('/').pop() : ''
  const free = name && there ? freeName(name, there) : name
  const path = made?.path ? made.path.replace(/[^/]*$/, free) : ''
  return (
    <div className="space-y-3">
      {(data?.problems || []).map((p) => <Note key={p}>nomad.toml (only staff see this): {p}</Note>)}
      {/* fix 91: why a site's own practice kits aren't offered (the gate says; only staff are shown) */}
      {program && kits?.ok && isStaff(currentUser()) && !viewingAs() && (kits.problems || []).map((p) => (
        <Note key={p}>Practice kits on {site} (only staff see this): {p}</Note>
      ))}
      {!programs.length ? (
        <Note>{site} has no job script templates yet: {cap(w.staff)} write them in the hub&apos;s nomad.toml ([[submit.templates]]).</Note>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">Program</span>
            {programs.map((p) => (
              <button key={p.program} type="button" onClick={() => setProgram(p.program)}
                      className={cn('rounded-md border px-2.5 py-1', program === p.program ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:bg-muted/40')}>
                {p.program}
              </button>
            ))}
          </div>
          {prog && (
            <label className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted-foreground">Version</span>
              <select value={module} onChange={(e) => setModule(e.target.value)}
                      className="rounded-md border border-border bg-background px-2 py-1 font-mono text-sm">
                {prog.versions.map((v) => <option key={v} value={v}>{v}{v === prog.choose ? ' (usual)' : ''}</option>)}
              </select>
              <span className="text-xs text-muted-foreground">the modules {site} has</span>
            </label>
          )}
          {prog && options.map((o) => (
            <div key={o.name} role="radiogroup" aria-label={o.label} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted-foreground">{o.label}</span>
              {o.choices.map((c, i) => {
                const on = (choose[o.name] || 1) === i + 1
                return (
                  <button key={c.label} type="button" role="radio" aria-checked={on}
                          onClick={() => setChoose((was) => ({ ...was, [o.name]: i + 1 }))}
                          className={cn('rounded-md border px-2.5 py-1', on ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:bg-muted/40')}>
                    {c.label}{i === 0 ? <span className="text-xs text-muted-foreground"> (usual)</span> : null}
                  </button>
                )
              })}
            </div>
          ))}
          {prog && (
            <div className="space-y-1">
              <p className="text-sm text-muted-foreground">
                {prog.inputs?.length ? <>Its input: a file of yours ending in {prog.inputs.join(', ')}</>
                  : <>Its input: a folder of yours holding <span className="font-mono">{prog.folder}</span> (it runs there)</>}
              </p>
              {ours.length > 0 && (
                <Examples site={site} kits={ours} where={where} canCopy={canSave} practice={practice} onCopied={copied} />
              )}
              <Picker site={site} start={startAt} picked={input} onPick={setInput} accept={accept} canMkdir={canSave}
                      onList={(a) => setWhere(a.ok ? { ok: true, dir: a.dir, names: new Set(a.entries.map((e) => e.name)), more: a.more } : { ok: false })}
                      marker={prog.folder || undefined} onPickFolder={prog.folder ? setInput : undefined}
                      missing={prog.folder
                        ? <>No <span className="font-mono">{prog.folder}</span> here: {program} runs in the folder that holds it. Open that folder.</>
                        : <>No file of yours here ending in {(prog.inputs || []).join(', ')}: open the folder that holds your input.</>} />
            </div>
          )}
          {made?.busy && <Waiting what="Writing the script" />}
          {made?.error && <Problem>{made.error}</Problem>}
          {made?.text && (
            <div className="space-y-2 rounded-md border border-emerald-500/30 p-3">
              <p className="text-sm">
                The {program} script for <span className="font-mono">{input.split('/').pop()}</span>, with {module}. Read it,
                change what you like, and save it: then nomad sizes it from your past runs, and you send it as with any script.
              </p>
              {made.kit && (
                <Note>
                  {made.practice} It is made small
                  ({[made.sizes?.cpus && `${made.sizes.cpus} CPU${made.sizes.cpus === 1 ? '' : 's'}`,
                    made.sizes?.gpus ? `${made.sizes.gpus} GPU${made.sizes.gpus === 1 ? '' : 's'}` : null,
                    made.sizes?.mem, made.sizes?.time && `at most ${made.sizes.time}`].filter(Boolean).join(', ')}
                  {made.partition ? `; in ${made.partition}, where practice runs start soon` : ''}).
                  {practice?.kit.recorded_text ? ` To compare once it has run: ${practice.kit.recorded_text}` : ''}
                </Note>
              )}
              {there && free !== name && (
                <Note><span className="font-mono">{name}</span> is there already, so this one is <span className="font-mono">{free}</span> (change it below if you like).</Note>
              )}
              {(made.outputs || []).filter((o) => there?.has(o)).map((o) => (
                <Note key={o}><span className="font-mono">{o}</span> is in that folder already: this job will write over it.</Note>
              ))}
              {there?.partial && (made.outputs || []).length > 0 && (
                <Note>
                  nomad couldn&apos;t see all of that folder, so it can&apos;t say whether {made.outputs.join(', ')} {made.outputs.length === 1 ? 'is' : 'are'} there
                  already (the job would write over {made.outputs.length === 1 ? 'it' : 'them'}). Saving never writes over a file.
                </Note>
              )}
              {!there ? <Waiting what="Looking in that folder" /> : canSave ? (
                <ScriptEditor key={`${path}|${module}|${chosen}|${made.text.length}`} site={site} askGate={askGate} fresh
                              shown={{ script: path, text: made.text, sha256: null }} onSaved={onSaved} />
              ) : (
                <>
                  <pre className="max-h-80 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{made.text}</pre>
                  <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                    Saving scripts from here isn&apos;t on for {site}: put this text in <span className="font-mono">{path}</span> there,
                    then pick it under A script of mine.
                    <button type="button" onClick={() => navigator.clipboard?.writeText(made.text)}
                            className="inline-flex items-center gap-1 text-brand-400 hover:underline">
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" /> Copy
                    </button>
                  </p>
                </>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}

// nomad's sizing, and your own values beside it.
function wrong(mine) {
  const out = {}
  for (const k of FIELDS) {
    const v = String(mine[k] ?? '').trim()
    if (v && !(RULES[k][0].test(v) && RULES[k][1](v))) out[k] = RULES[k][2]
  }
  return out
}

// A cluster's partitions, as its nodes say (the Nodes page's data), read once.
const partitionLists = new Map()
async function partitionsOf(site) {
  if (!partitionLists.has(site)) {
    partitionLists.set(site, fetch('/api/nodes/').then((r) => (r.ok ? r.json() : { clusters: [] })).then((d) => {
      const out = new Set()
      for (const c of d.clusters || []) {
        if (c.site !== site && c.cluster !== site) continue
        for (const n of c.nodes || []) for (const p of String(n.partitions || '').split(',')) if (p.trim()) out.add(p.trim())
      }
      return [...out]
    }).catch(() => { partitionLists.delete(site); return [] }))
  }
  return partitionLists.get(site)
}

function Sizing({ site, plan, mine, setMine, keep, setKeep, scratch, setScratch }) {
  const choices = plan?.choices || {}
  const bad = keep ? {} : wrong(mine)
  // Tab in Yours' partition (1.81.1): the cluster's partitions, as its nodes say
  // (Where it starts soonest says which you may use).
  const partBox = useRef(null)
  const partTab = useTabComplete(async (t) => completeFrom(await partitionsOf(site), t),
    (v) => setMine((m) => ({ ...m, partition: v })))
  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full min-w-[620px] text-sm">
          <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-3 py-2 font-medium" />
              <th className="px-3 py-2 font-medium">The job asks</th>
              <th className="px-3 py-2 font-medium">nomad suggests</th>
              <th className="px-3 py-2 font-medium">Why</th>
              <th className="px-3 py-2 font-medium">Yours</th>
            </tr>
          </thead>
          <tbody>
            {FIELDS.map((k) => {
              const c = choices[k] || {}
              return (
                <tr key={k} className="border-t border-border align-top">
                  <td className="px-3 py-2 font-medium">{LABELS[k]}</td>
                  <td className="px-3 py-2 text-muted-foreground">{c.asked_text || '—'}</td>
                  <td className={cn('px-3 py-2', c.changed && 'font-semibold')}>{c.value_text || '—'}</td>
                  <td className="px-3 py-2 text-muted-foreground">{c.reason || ''}</td>
                  <td className="px-3 py-2">
                    <input value={mine[k] ?? ''} disabled={keep} placeholder={HINTS[k]} aria-label={`Your ${LABELS[k]}`}
                           aria-invalid={!!bad[k]} maxLength={k === 'partition' ? 64 : 16}
                           ref={k === 'partition' ? partBox : undefined} autoComplete="off"
                           onKeyDown={k === 'partition' ? partTab.onKeyDown : undefined}
                           onChange={(e) => { setMine({ ...mine, [k]: e.target.value }); if (k === 'partition') partTab.clear() }}
                           className={cn('w-32 rounded-md border bg-background px-2 py-1 font-mono text-sm disabled:opacity-40',
                             bad[k] ? 'border-red-500' : 'border-border')} />
                    {bad[k] && <p className="mt-1 text-xs text-red-400">{bad[k]}</p>}
                    {k === 'partition' && <TabChoices tab={partTab} input={partBox} className="mt-1 max-w-xs" />}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {(plan?.notes || []).length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
          {plan.notes.map((n, i) => <li key={i}>{n}</li>)}
        </ul>
      )}
      {(plan?.problems || []).length > 0 && (
        <Problem>Slurm would likely refuse it as it stands: {plan.problems.join(' ')}</Problem>
      )}
      <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
          Keep the job's own values (nomad only checks and tags it)
        </label>
        <label className="flex items-center gap-2">
          Local scratch
          <select value={scratch} onChange={(e) => setScratch(e.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1 text-sm">
            <option value="">nomad's choice (on for a job on one node)</option>
            <option value="on">on</option>
            <option value="off">off: run in its folder</option>
          </select>
          <InfoTip label="Local scratch">
            On: the job's folder is copied to its node's local scratch, it runs there, and what it makes or changes
            comes back to its folder when it ends (checked file by file). Off: it runs where it is.
          </InfoTip>
        </label>
      </div>
    </div>
  )
}

// Where it starts soonest (fix 79): what each kind of partition is, to the person.
const ROLES = {
  yours: "your lab's condo",
  shared: 'shared',
  default: 'the default partition',
  guest: "labs' condos, as a guest",
  overflow: 'big-memory nodes, for a short job',
}

const waitText = (s) => {
  if (s == null) return '—'
  if (s < 120) return 'starts at once'
  if (s < 5400) return `about ${Math.round(s / 60)} min`
  if (s < 172800) return `about ${Math.round(s / 3600)} h`
  return `about ${Math.round(s / 86400)} days`
}

const fullDate = (t) => t.toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

const startText = (r) => {
  if (r.soon) return 'now'
  if (!r.start) return '—'
  const t = new Date(r.start)
  if (Number.isNaN(t.getTime())) return r.start
  // Where jobs have no time limits Slurm puts the start a year or so away: it can't say when.
  if (r.later) return "later (Slurm can't say when)"
  return t.toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23' })
}

function WhereItStarts({ site, script, job, sha256, v, chosen, keep, onUse }) {
  const [a, setA] = useState(null)
  const [busy, setBusy] = useState(null)
  const [fastest, setFastest] = useState(false)
  const [skipped, setSkipped] = useState(null)
  // Read after the answer comes: what is so then, not when it was asked.
  const alive = useRef(true)
  const fastestNow = useRef(false)
  const chosenNow = useRef(chosen)
  const keepNow = useRef(keep)
  chosenNow.current = chosen
  keepNow.current = keep
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])   // StrictMode mounts twice
  // Asked again for other values: an answer for the ones before is dropped.
  const key = JSON.stringify([site, script, job, sha256, v.cpus, v.mem, v.time, v.gpus, v.keep])
  const asked = useRef(key)
  useEffect(() => { setA(null); setSkipped(null); asked.current = key }, [key])
  const pick = (p) => { if (!keepNow.current) onUse(p) }
  const look = async () => {
    const forKey = key
    const chosenThen = chosenNow.current
    setBusy('Asking Slurm')
    setSkipped(null)
    const body = job ? { site, op: 'where', job, sha256 } : { site, op: 'where', script, sha256 }
    for (const k of ['cpus', 'mem', 'time', 'gpus', 'keep']) if (v[k] !== undefined) body[k] = v[k]
    const r = await askGate(body, (sec) => { if (alive.current) setBusy(`Asking Slurm (${sec} s)`) })
    if (!alive.current) return
    setBusy(null)
    if (asked.current !== forKey) return
    setA(r)
    if (fastestNow.current && r.ok && r.fastest && !keepNow.current) {
      // the person chose a partition while Slurm was asked: theirs stands
      if (chosenNow.current !== chosenThen) setSkipped(r.fastest)
      else pick(r.fastest)
    }
  }
  const rows = useMemo(() => (a?.ok ? fastestFirst(a.rows) : []), [a])
  return (
    <div className="space-y-2 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={look} disabled={!!busy}
                className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-muted/40 disabled:opacity-50">
          <Timer className="h-4 w-4" aria-hidden="true" /> Where would it start soonest?
        </button>
        <label className={cn('flex items-center gap-2 text-sm', keep && 'text-muted-foreground')}>
          <input type="checkbox" checked={fastest && !keep} disabled={keep} onChange={(e) => {
            setFastest(e.target.checked)
            fastestNow.current = e.target.checked
            if (e.target.checked && a?.ok && a.fastest) pick(a.fastest)
          }} />
          Fastest start: use nomad&apos;s pick
        </label>
        <InfoTip label="Where it starts">
          For each partition you may use, Slurm says when this job would start there, as it is now (nothing is
          submitted to ask). They are listed fastest first: those it would start now, then by when it would start
          them, then &quot;later&quot;, then those Slurm couldn&apos;t be asked about; those you can&apos;t use go last.
          Ties: nomad&apos;s pick first, then the shorter usual wait, then the site&apos;s order (your lab&apos;s condo,
          the shared nodes, other labs&apos; condos as a guest for jobs within the guest limit, and the few big-memory
          nodes, for a short job only, with some always left for jobs that need them). Slurm&apos;s times are its plan
          at this moment: jobs end early and others arrive; where jobs have no time limit it can only say now or
          later. Fastest start never picks another lab&apos;s condo for you unless the site allows it.
        </InfoTip>
      </div>
      {keep && <Note>You are keeping the script&apos;s own values, so the partition is the script&apos;s: untick that above to choose one here.</Note>}
      {busy && <Waiting what={busy} />}
      {a && !a.ok && <Problem>{a.error}</Problem>}
      {a?.ok && a.error && <Note>Slurm wasn&apos;t asked: {a.error}</Note>}
      {a?.ok && a.note && <Note>{a.note}</Note>}
      {a?.ok && a.why && <Note>{a.why}</Note>}
      {skipped && <Note>You chose a partition while Slurm was asked, so nomad&apos;s pick ({skipped}) wasn&apos;t put in: Use it below if you want it.</Note>}
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr>
                <th className="py-1 pr-3 font-medium">Partition</th>
                <th className="py-1 pr-3 font-medium">What it is</th>
                <th className="py-1 pr-3 font-medium">Would start</th>
                <th className="py-1 pr-3 font-medium">Usually waits</th>
                <th className="py-1 pr-3 font-medium" />
                <th className="py-1 font-medium" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const t = r.start ? new Date(r.start) : null
                const when = t && !Number.isNaN(t.getTime()) ? `Slurm's plan: ${fullDate(t)}` : undefined
                return (
                  <tr key={r.partition} className={cn('border-t border-border align-top', r.recommended && 'bg-brand-500/10')}>
                    <td className="py-1.5 pr-3 font-mono">
                      {r.partition}
                      {(r.aliases || []).length > 0 && <div className="text-[12px] text-muted-foreground">also {r.aliases.join(', ')}</div>}
                    </td>
                    <td className="py-1.5 pr-3">
                      {ROLES[r.role] || r.role}
                      {r.role === 'guest' && (r.condos || []).length > 0 && (
                        <div className="text-[12px] text-muted-foreground">{r.condos.join(', ')}</div>
                      )}
                    </td>
                    <td title={when} className={cn('py-1.5 pr-3', r.soon && r.allowed && 'font-semibold text-green-500',
                      !r.allowed && 'text-muted-foreground')}>
                      {r.error ? '—' : startText(r)}
                      {r.later && when && <div className="text-[12px] text-muted-foreground">{fullDate(t)}</div>}
                    </td>
                    <td className="py-1.5 pr-3 text-muted-foreground">{waitText(r.usual_wait_s)}</td>
                    <td className="py-1.5 pr-3 text-xs text-muted-foreground">
                      {r.recommended ? <span className="font-medium text-foreground">nomad&apos;s pick</span> : r.why}
                    </td>
                    <td className="py-1.5">
                      {chosen === r.partition ? <span className="whitespace-nowrap text-xs text-green-500">chosen</span> : (
                        <button type="button" disabled={!r.allowed || keep} onClick={() => pick(r.partition)}
                                title={keep ? "You are keeping the script's own values" : undefined}
                                className="whitespace-nowrap text-xs text-brand-400 hover:underline disabled:text-muted-foreground disabled:no-underline">
                          Use it
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function values(mine, keep, scratch) {
  const out = {}
  if (keep) out.keep = true
  else {
    for (const k of FIELDS) {
      const v = String(mine[k] ?? '').trim()
      if (v) out[k] = (k === 'cpus' || k === 'gpus') ? Number(v) : v
    }
  }
  if (scratch === 'on') out.localscratch = true
  if (scratch === 'off') out.localscratch = false
  return out
}

function command(script, again, v) {
  const parts = ['nomad', 'submit']
  if (again) parts.push('--again', again)
  for (const k of FIELDS) if (v[k] != null) parts.push(`--${k}`, String(v[k]))
  if (v.keep) parts.push('--keep')
  if (v.localscratch === true) parts.push('--localscratch')
  if (v.localscratch === false) parts.push('--no-localscratch')
  if (script) parts.push(/^[A-Za-z0-9_./-]+$/.test(script) ? script : `'${script.replace(/'/g, "'\\''")}'`)
  return parts.join(' ')
}

function Sent({ a, onLookAgain, onDetails }) {
  if (!a) return null
  if (!a.ok) {
    return (
      <div className="space-y-2">
        <Problem>{a.error || 'It was not sent.'}</Problem>
        {String(`${a.error || ''} ${a.said || ''}`).includes(CHANGED) && (
          <button type="button" onClick={onLookAgain} className="text-sm font-medium text-brand-400 hover:underline">
            Look at it again
          </button>
        )}
        {a.said && <pre className="max-h-72 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{a.said}</pre>}
      </div>
    )
  }
  return (
    <div className="space-y-2">
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
        <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden="true" /> {a.job ? `Submitted job ${a.job}.` : 'Submitted.'}
        {a.job && (
          <button type="button" onClick={() => onDetails(a.job)} className="font-medium text-brand-400 hover:underline">
            Its details
          </button>
        )}
      </p>
      {a.warning && <p className="text-sm text-amber-400">{a.warning}</p>}
      {a.output && <p className="text-sm text-muted-foreground">Its output: <span className="font-mono">{a.output}</span></p>}
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">What nomad said</summary>
        <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{a.said}</pre>
      </details>
    </div>
  )
}

// One job of yours, as the cluster has it now (nomad-gate's `job`, fix 76):
// Slurm's view of it, its accounting (each step's time, memory and CPU), and
// the end of its output, read as you.
const SHOWN = [
  ['JobState', 'State'], ['Reason', 'Why it waits'], ['RunTime', 'Has run'], ['TimeLimit', 'Time limit'],
  ['SubmitTime', 'Submitted'], ['StartTime', 'Started'], ['EndTime', 'Ends or ended'], ['Partition', 'Partition'],
  ['NodeList', 'Nodes'], ['NumCPUs', 'CPUs'], ['MinMemoryNode', 'Memory per node'], ['MinMemoryCPU', 'Memory per CPU'],
  ['TRES', 'Resources'], ['ExitCode', 'Exit code'], ['WorkDir', 'Folder'], ['Command', 'Script'],
]
const STEPS = ['JobID', 'State', 'Elapsed', 'MaxRSS', 'TotalCPU', 'ExitCode']

function JobDetail({ site, job }) {
  const [a, setA] = useState(null)
  const [busy, setBusy] = useState(false)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const load = () => {
    setBusy(true)
    askGate({ site, op: 'job', job }).then((x) => { if (live.current) { setA(x); setBusy(false) } })
  }
  useEffect(load, [site, job])                  // eslint-disable-line react-hooks/exhaustive-deps
  const me = currentUser()?.username
  if (!a) return <Waiting what={`Asking ${site} about job ${job}`} />
  if (!a.ok) return <Problem>{a.error}</Problem>
  const now = a.now || {}
  const first = (a.acct || [])[0] || {}
  const rows = SHOWN.map(([k, label]) => [label, now[k]])
    .filter(([label, v]) => v && v !== 'None' && v !== '(null)' && !(label === 'Why it waits' && now.JobState !== 'PENDING'))
  if (!a.now?.JobState && first.State) {
    rows.unshift(['State', first.State], ['Ran', first.Elapsed], ['Time limit', first.Timelimit],
                 ['Started', first.Start], ['Ended', first.End], ['Nodes', first.NodeList], ['Exit code', first.ExitCode],
                 ['Folder', first.WorkDir])
  }
  return (
    <div className="space-y-3 py-1">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <button type="button" onClick={load} disabled={busy}
                className="flex items-center gap-1 text-brand-400 hover:underline disabled:opacity-50">
          <RefreshCw className={cn('h-3.5 w-3.5', busy && 'animate-spin')} aria-hidden="true" /> Ask again
        </button>
        <Link to={jobLink({ job_id: job, site }, { me, mine: true })} className="text-brand-400 hover:underline">
          Its page in My jobs
        </Link>
        <span className="text-xs text-muted-foreground">(there once the hub has it: a few minutes after it starts)</span>
      </div>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {rows.filter(([, v]) => v).map(([label, v]) => (
          <div key={label} className="flex min-w-0 gap-2">
            <dt className="shrink-0 text-muted-foreground">{label}</dt>
            <dd className="min-w-0 break-all font-mono text-xs leading-5">{v}</dd>
          </div>
        ))}
      </dl>
      {(a.acct || []).length > 0 && (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full min-w-[520px] text-xs">
            <thead className="bg-muted/40 text-left text-muted-foreground">
              <tr>{['Step', 'State', 'Time', 'Most memory', 'CPU time', 'Exit'].map((h) => <th key={h} className="px-2 py-1.5 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {a.acct.map((r) => (
                <tr key={r.JobID} className="border-t border-border font-mono">
                  {STEPS.map((k) => <td key={k} className="px-2 py-1">{r[k] || '—'}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {/* fix 92: a practice run's What to look at, beside the kit's recorded run */}
      {a.practice && (
        <PracticeLook p={a.practice}
                      where="Its time, memory and cores: Time, Most memory and CPU time in the table above (CPU time over Time is about the cores it kept busy), beside what it asked for." />
      )}
      {(a.output || []).map((o) => (
        <div key={o.path} className="space-y-1">
          <p className="text-xs text-muted-foreground">
            The end of <span className="font-mono">{o.path}</span>
            {o.size != null ? ` (${size(o.size)})` : ''}{o.cut ? ': its last lines' : ''}
          </p>
          {o.error ? <Problem>{o.path}: {o.error}</Problem> : (
            <pre className="max-h-96 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{o.tail || '(empty so far)'}</pre>
          )}
        </div>
      ))}
    </div>
  )
}

// Drawn anew for each cluster (key={site}), so one cluster's jobs never show under another's name.
function JobsThere({ site, tick, focus }) {
  const [a, setA] = useState(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const live = useRef(true)
  useEffect(() => { live.current = true; return () => { live.current = false } }, [])
  const load = () => {
    setBusy(true)
    askGate({ site, op: 'jobs' }).then((x) => { if (live.current) { setA(x); setBusy(false) } })
  }
  useEffect(load, [tick])                      // eslint-disable-line react-hooks/exhaustive-deps
  const cancel = async (job) => {
    if (!window.confirm(`Cancel job ${job} on ${site}?`)) return
    setDone({ job, busy: true })
    const x = await askGate({ site, op: 'cancel', job })
    if (!live.current) return
    setDone({ job, ...x })
    load()
  }
  const said = done
  const jobs = a?.jobs || []
  const [opened, setOpened] = useState(null)
  useEffect(() => { if (focus?.job) setOpened(focus.job) }, [focus])
  const toggle = (e, job) => {
    if (e.target.closest('button, a') && !e.target.closest('[data-row]')) return
    setOpened((o) => (o === job ? null : job))
  }
  return (
    <section className="space-y-3" aria-labelledby="there">
      <div className="flex flex-wrap items-baseline gap-3">
        <h2 id="there" className="text-lg font-semibold">My jobs on {site} now</h2>
        <button type="button" onClick={load} disabled={busy}
                className="flex items-center gap-1 text-sm text-brand-400 hover:underline disabled:opacity-50">
          <RefreshCw className={cn('h-3.5 w-3.5', busy && 'animate-spin')} aria-hidden="true" /> Ask again
        </button>
      </div>
      {said && !said.busy && (said.ok ? <p className="text-sm text-muted-foreground">Job {said.job} cancelled.</p>
        : <Problem>Job {said.job} wasn't cancelled: {said.error || said.said}</Problem>)}
      {busy && !a ? <Waiting what={`Asking ${site}`} /> : a && !a.ok ? <Problem>{a.error}</Problem> : !jobs.length ? (
        <p className="rounded-lg border border-border bg-card p-4 text-sm text-muted-foreground">Nothing running or waiting on {site}.</p>
      ) : (
        // On a phone (fix 157): the job, its state and Cancel, with its time and
        // where under its number, so that the list and a job opened under it
        // fit the screen. relative: the screen-reader words stay in the box.
        <div className="relative overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-sm sm:min-w-[640px]">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Job</th><th className="px-3 py-2 font-medium">State</th>
                <th className="hidden px-3 py-2 font-medium sm:table-cell">Time / limit</th><th className="hidden px-3 py-2 font-medium sm:table-cell">Where</th>
                <th className="px-3 py-2"><span className="sr-only">Cancel</span></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <Fragment key={j.job}>
                  <tr onClick={(e) => JOB.test(j.job) && toggle(e, j.job)}
                      className={cn('border-t border-border align-top', JOB.test(j.job) && 'cursor-pointer hover:bg-muted/30')}>
                    <td className="px-3 py-2 max-sm:[overflow-wrap:anywhere]">
                      {JOB.test(j.job) ? (
                        <button type="button" data-row aria-expanded={opened === j.job} className="flex items-center gap-1 text-left">
                          {opened === j.job ? <ChevronDown className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                          <span className="shrink-0 font-mono font-medium">{j.job}</span>
                          <span className="min-w-0 text-muted-foreground">{j.name}</span>
                          <span className="sr-only">: its details</span>
                        </button>
                      ) : (
                        // An array's tasks still waiting (4242_[1-100]): one row for them all, no details here.
                        <span title="An array's tasks still waiting: their details and Cancel are on the cluster (scancel ARRAY_ID)">
                          <span className="font-mono font-medium">{j.job}</span> <span className="text-muted-foreground">{j.name}</span>
                        </span>
                      )}
                      <div className="text-xs text-muted-foreground sm:hidden">{[`${j.time} / ${j.limit}`, j.where].filter(Boolean).join(' · ')}</div>
                    </td>
                    <td className="px-3 py-2" title={j.state}>{stateWord(j.state)}</td>
                    <td className="hidden px-3 py-2 text-muted-foreground sm:table-cell">{j.time} / {j.limit}</td>
                    <td className="hidden px-3 py-2 text-muted-foreground sm:table-cell">{j.where}</td>
                    <td className="px-3 py-2 text-right">
                      {JOB.test(j.job) && (
                        <button type="button" onClick={() => cancel(j.job)} disabled={said?.busy}
                                className="rounded-md border border-border px-2 py-1 text-xs hover:bg-accent disabled:opacity-50">Cancel</button>
                      )}
                    </td>
                  </tr>
                  {opened === j.job && (
                    <tr className="border-t border-border bg-muted/10">
                      {/* On a phone, as wide as the list and no wider: its steps' table scrolls in its own box (fix 157). */}
                      <td colSpan={5} className="px-3 py-2"><div className="max-sm:w-0 max-sm:min-w-full"><JobDetail site={site} job={j.job} /></div></td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {opened && a?.ok && !jobs.some((j) => j.job === opened) && (
        // A job no longer running or waiting (it ended, or just started and isn't listed yet): its details still.
        <div className="rounded-lg border border-border p-3">
          <p className="mb-2 text-sm font-medium">Job <span className="font-mono">{opened}</span></p>
          <JobDetail key={opened} site={site} job={opened} />
        </div>
      )}
    </section>
  )
}

const RUN_FIELDS = [['cpus', 'Cores', 'e.g. 4'], ['mem', 'Memory', 'e.g. 8G'], ['time', 'Time limit', 'e.g. 4:00:00'],
  ['gpus', 'GPUs', 'e.g. 1']]

// Fix 148: a job on a lab machine -- no Slurm, no queue: started there now, as you, or the page says why.
function MachineSubmit({ site, lab, runs }) {
  const [home, setHome] = useState(null)
  const [facts, setFacts] = useState(null)
  const [script, setScript] = useState('')
  const [text, setText] = useState(null)
  const [mine, setMine] = useState(null)
  const [sent, setSent] = useState(null)
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let gone = false
    askGate({ site, op: 'version' }).then((a) => {
      if (!gone) setHome(a.ok ? { home: a.home || '/', runs: a.runs === true } : { error: a.error })
    })
    return () => { gone = true }
  }, [site])
  useEffect(() => {
    if (!home?.runs) return undefined
    let gone = false
    askGate({ site, op: 'machine' }).then((a) => { if (!gone) setFacts(a) })
    return () => { gone = true }
  }, [site, home, tick])
  useEffect(() => {
    setText(null); setSent(null); setMine(null)
    if (!script) return undefined
    let gone = false
    askGate({ site, op: 'show', script }).then((a) => { if (!gone) setText(a) })
    return () => { gone = true }
  }, [site, script])
  // The first values once both are known: the script's own #SBATCH lines where they fit what is free.
  useEffect(() => { if (text?.ok && facts?.ok && mine == null) setMine(firstValues(text.text, facts)) }, [text, facts, mine])
  // Once started, the values are that job's: what is free now is for the next one (Start another).
  const wrong = mine && !sent?.ok ? runProblems(mine, facts?.ok ? facts : null, runs?.most_hours) : {}
  const start = async () => {
    setBusy(true)
    setSent(null)
    const a = await askGate({ site, op: 'start', script, sha256: text.sha256, cpus: Number(mine.cpus),
                              mem: mine.mem.trim(), time: mine.time.trim(),
                              ...(facts?.gpus ? { gpus: Number(String(mine.gpus || '0').trim() || 0) } : {}) })
    setSent(a)
    setBusy(false)
    setTick((t) => t + 1)
  }
  return (
    <>
      <Note>
        {site} is a lab machine{lab ? ` of ${lab}` : ''}, with no queue: a job starts there now, as you, or the
        page says why. It runs at the lowest priority on cores of its own, so whoever sits at the machine comes
        first; it is stopped past its time or its memory, and sees only the GPUs it asks for.
      </Note>
      {home == null ? <Waiting what={`Asking ${site}`} /> : home.error ? <Problem>{home.error}</Problem> : !home.runs ? (
        <Problem>Starting jobs from here isn&apos;t turned on on {site} yet (its nomad-gate: install-key --runs).</Problem>
      ) : (
        <>
          <Step n="1" title="The script">
            <Picker site={site} start={home.home} picked={script} onPick={setScript} />
            {script && <p className="text-sm">Chosen: <span className="font-mono">{script}</span></p>}
            {text?.ok && (
              <details className="text-sm">
                <summary className="cursor-pointer text-muted-foreground">The script (what is started)</summary>
                <pre className="mt-2 max-h-80 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{text.text}</pre>
              </details>
            )}
            {text?.ok && text.warning && <Note>{text.warning}. What is started is the text shown here, whatever happens to the file meanwhile.</Note>}
            {text && !text.ok && <Problem>{text.error}</Problem>}
          </Step>
          <Step n="2" title={`What it may use on ${site}`} muted={!script}>
            {!facts ? <Waiting what={`Asking ${site} what is free`} /> : !facts.ok ? <Problem>{facts.error}</Problem> : (
              <p className="text-sm text-muted-foreground">{machineWords(facts)}</p>
            )}
            {!script && (
              <p className="text-sm text-muted-foreground">
                Once a script is chosen above: how many cores, how much memory and how long. Its own #SBATCH lines
                are the first values, where they fit what is free.
              </p>
            )}
            {script && mine && (
              <div className={cn('grid gap-3', facts?.gpus ? 'sm:grid-cols-4' : 'sm:grid-cols-3')}>
                {RUN_FIELDS.filter(([k]) => k !== 'gpus' || facts?.gpus).map(([k, label, hint]) => (
                  <label key={k} className="space-y-1 text-sm">
                    <span className="text-muted-foreground">{label}</span>
                    <input type="text" value={mine[k]} placeholder={hint} disabled={busy}
                           onChange={(e) => setMine((m) => ({ ...m, [k]: e.target.value }))}
                           aria-invalid={Boolean(wrong[k])}
                           className={cn('w-full rounded-md border bg-background px-2 py-1.5 font-mono',
                             wrong[k] ? 'border-red-500/60' : 'border-border')} />
                    {wrong[k] && <span className="block text-xs text-red-400">{wrong[k]}</span>}
                  </label>
                ))}
              </div>
            )}
          </Step>
          <Step n="3" title={`Start it on ${site}`} muted={!script || !mine}>
            <p className="text-sm text-muted-foreground">
              It runs as you in the script&apos;s folder, through your login shell (your modules and settings), and
              writes its output beside it as nomad-run-ID.out. #SBATCH lines are comments here.
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" onClick={start}
                      disabled={busy || !text?.ok || !text?.sha256 || !mine || Object.keys(wrong).length > 0 || Boolean(sent?.ok) || facts?.ok === false}
                      className="flex items-center gap-2 rounded-md bg-brand-500 px-4 py-2 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
                <Send className="h-4 w-4" aria-hidden="true" /> Start on {site}
              </button>
              {sent?.ok && (
                <button type="button" onClick={() => setSent(null)} className="text-sm text-brand-400 hover:underline">Start another</button>
              )}
            </div>
            {busy && <Waiting what={`Starting it on ${site}`} />}
            {sent?.ok && (
              <p className="flex flex-wrap items-center gap-1.5 text-sm">
                <CheckCircle2 className="h-4 w-4 text-green-500" aria-hidden="true" />
                Started job <span className="font-mono">{sent.run}</span> on {sent.cores?.length === 1 ? 'core' : 'cores'}{' '}
                {(sent.cores || []).join(', ')}{sent.gpus ? ` with ${sent.gpus === 1 ? 'GPU' : 'GPUs'} ${(sent.gpu_ids || []).join(', ')}` : ''}.
                Its output: <span className="font-mono">{sent.output}</span>
              </p>
            )}
            {sent && !sent.ok && <Problem>{sent.error}</Problem>}
          </Step>
          <MachineRunsThere site={site} tick={tick} onChanged={() => setTick((t) => t + 1)} />
        </>
      )}
    </>
  )
}

export function SubmitPage() {
  const [params, setParams] = useSearchParams()
  const { data, loading, error } = useApi('/submit/clusters')
  const clusters = useMemo(() => data?.clusters || [], [data])
  // Fix 148: the lab machines you may send jobs to (no queue there: a job starts now).
  const machines = useMemo(() => data?.machines || [], [data])
  // Fix 133: the clusters where you have no account (their gate said so, asked as you).
  const { data: accounts } = useApi('/home/accounts')
  const noAccount = useMemo(() => new Set(missing(accounts)), [accounts])
  const askedAgain = params.get('again') || ''
  const again = JOB.test(askedAgain) ? askedAgain : ''
  const site = params.get('site') || (data && !data.may && machines[0]?.name)
    || (clusters.find((c) => c.mode === 'gate' && !noAccount.has(c.name))
    || clusters.find((c) => c.mode === 'gate') || clusters[0] || machines[0])?.name || ''
  const cluster = clusters.find((c) => c.name === site)
  const machine = cluster ? null : machines.find((m) => m.name === site)
  const [home, setHome] = useState(null)
  // ?script= (back from a campus sign-in to confirm a save, fix 78): that script again.
  const [script, setScript] = useState(() => {
    const p = params.get('script') || ''
    return p.startsWith('/') && !p.includes('/../') && p.length < 4096 ? p : ''
  })
  const [saved, setSaved] = useState(null)
  const [making, setMaking] = useState(false)          // fix 81: making a script from a template
  // A text file of yours open to edit (fix 79): its path, and what read gave
  const [fileOpen, setFileOpen] = useState(null)
  const [fileText, setFileText] = useState(null)
  const [fileSaved, setFileSaved] = useState(null)
  const [fileTick, setFileTick] = useState(0)
  useEffect(() => { setFileOpen(null); setFileText(null); setFileSaved(null); setMaking(false) }, [site])
  useEffect(() => {
    setFileText(null)
    if (!fileOpen) return undefined
    let gone = false
    askGate({ site, op: 'read', path: fileOpen }).then((a) => { if (!gone) setFileText(a) })
    return () => { gone = true }
  }, [site, fileOpen, fileTick])
  const [text, setText] = useState(null)
  const [plan, setPlan] = useState(null)
  const [mine, setMine] = useState({})
  const [keep, setKeep] = useState(false)
  const [scratch, setScratch] = useState('')
  const [wait, setWait] = useState(null)
  const [sent, setSent] = useState(null)
  const [tick, setTick] = useState(0)
  const [look, setLook] = useState(0)            // "Look at it again": the script shown (and sized) anew
  const [focus, setFocus] = useState(null)       // a job whose details to open below
  const sending = useRef(false)
  const gate = cluster?.mode === 'gate' && data?.may && !noAccount.has(site)
  const team = useTeam()
  const ask = askFor(accounts?.ask, team)
  const viewing = viewingAs()
  // Saving scripts is on here only when the cluster says so too (its gate, 1.25.3: serve --edit).
  const [editHere, setEditHere] = useState(false)

  // Where you start looking: your home folder there (nomad-gate says).
  const lastSite = useRef(site)
  useEffect(() => {
    // Another cluster starts afresh (a script named in the address stays for its own).
    if (lastSite.current && lastSite.current !== site) setScript('')
    lastSite.current = site
    setHome(null); setText(null); setPlan(null); setSent(null); setEditHere(false)
    if (!gate || again) return
    let gone = false
    askGate({ site, op: 'version' }).then((a) => {
      if (gone) return
      setHome(a.ok ? (a.home || '/') : { error: a.error })
      setEditHere(Boolean(a.ok && a.edit === true))
    })
    return () => { gone = true }
  }, [site, gate, again])

  // Sized as soon as there is something to size; a late answer for what was
  // chosen before is dropped.
  useEffect(() => {
    setPlan(null); setText(null); setSent(null); setWait(null)        // looked at again: your values stay
    if (!gate || !(script || again)) return
    let gone = false
    setWait('nomad is sizing it from your past runs')
    const body = again ? { site, op: 'size', job: again } : { site, op: 'size', script }
    askGate(body, (s) => { if (!gone) setWait(`nomad is sizing it from your past runs (${s} s)`) })
      .then((a) => {
        if (gone) return
        setPlan(a); setWait(null)
        // Sent again: the script it runs is shown too, and what is sent is that text.
        if (again && a.ok) {
          const s = a.plan?.script
          if (!s) setText({ ok: false, error: "nomad doesn't know this job's script, so it can't be sent again from here" })
          else askGate({ site, op: 'show', script: s }).then((t) => { if (!gone) setText(t) })
        }
      })
    if (script) askGate({ site, op: 'show', script }).then((a) => { if (!gone) setText(a) })
    return () => { gone = true }
  }, [site, gate, script, again, look])                // eslint-disable-line react-hooks/exhaustive-deps
  // Another script, job or cluster: your values and the opened job start afresh.
  useEffect(() => { setMine({}); setKeep(false); setScratch(''); setFocus(null) }, [site, script, again])

  const v = values(mine, keep, scratch)
  const invalid = !keep && Object.keys(wrong(mine)).length > 0
  // What is being sent: its answer shows only while the page is still on it.
  const target = `${site}|${again}|${script}`
  const current = useRef(target)
  current.current = target
  const [busySending, setBusySending] = useState(false)
  const send = async () => {
    if (sending.current) return
    sending.current = true
    setBusySending(true)
    const sentFor = target
    const what = again ? 'Sending it again' : 'Submitting'
    setSent(null)
    setWait(what)
    let a
    try {
      // The text you were shown is what is sent: its sha256 goes with it (nomad 1.25.1).
      const pin = { sha256: text?.sha256 }
      const body = again ? { site, op: 'again', job: again, ...pin, ...v } : { site, op: 'submit', script, ...pin, ...v }
      a = await askGate(body, (s) => { if (current.current === sentFor) setWait(`${what} (${s} s)`) })
    } catch {
      a = { ok: false, maybe: true, error: `the page lost track of it${LOST}` }
    } finally {
      sending.current = false
      setBusySending(false)
    }
    if (current.current === sentFor) { setSent(a); setWait(null) }
    setTick((t) => t + 1)
  }
  // Once sent (or maybe sent), not again by a second click: "Send another" says so.
  const sentOnce = sent && (sent.ok || sent.maybe)

  if (loading && !data) return <Waiting what="Loading" />
  if (error) return <Problem>The page could not be loaded ({error}).</Problem>

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-3">
          <Send className="h-6 w-6 text-brand-500" aria-hidden="true" />
          <h1 className="text-2xl font-semibold tracking-tight">{again ? `Run job ${again} again` : 'Submit a job'}</h1>
        </div>
        <p className="max-w-3xl text-sm text-muted-foreground">
          {again ? 'nomad sizes it from how it ran and your other runs; change what you like, and it is sent again as you, with its own script and arguments.'
            : machine ? 'A job script of yours on a lab machine: started there now, as you, with the cores, memory and time you give it.'
              : 'A job script of yours on a cluster: nomad sizes it from your past runs, you change what you like, and it is sent as you, as nomad submit would there.'}
        </p>
      </div>

      {data && !data.available && <Problem>{data.why}</Problem>}
      {viewing && (
        // Fix 80: why the page is empty while viewing as someone (it asks the cluster as the person signed in).
        <Note>
          {viewing.view_as_by ? `You (${viewing.view_as_by}) are` : 'You are'} viewing as {viewing.username}, read only.
          This page works on a cluster as the person signed in: it opens their folders there through the
          cluster&apos;s nomad-gate, sizes their scripts from their past runs, and sends jobs as them. Viewing as
          someone isn&apos;t them asking, so nothing of theirs is read or sent from here, and the page stays empty.
          Their jobs are on{' '}
          <Link to={`/edu/explain?user_name=${encodeURIComponent(viewing.username || '')}`} className="text-brand-400 hover:underline">My jobs</Link>
          {' '}in this view. To use this page yourself, go Back to my view (at the top).
        </Note>
      )}
      {data?.available && !data.may && !viewing && !machine && <Problem>{data.why}</Problem>}
      {askedAgain && !again && <Problem>“{askedAgain.slice(0, 40)}” isn't a job number.</Problem>}
      {data?.available && site && (clusters.length > 0 || machines.length > 0) && !cluster && !machine && (
        <Problem>{site} isn't one of the clusters this Console sends jobs to: choose one below.</Problem>
      )}

      {(clusters.length > 0 || machines.length > 0) && !viewing && (
        <label className="flex flex-wrap items-center gap-2 text-sm">
          {machines.length ? 'Where' : 'Cluster'}
          {/* A job's number is its cluster's: another cluster starts a new job. */}
          <select value={cluster || machine ? site : ''} onChange={(e) => setParams({ site: e.target.value })} disabled={busySending}
                  className="rounded-md border border-border bg-background px-2 py-1.5 text-sm disabled:opacity-50">
            {!cluster && !machine && <option value="">{machines.length ? 'choose a cluster or a lab machine' : 'choose a cluster'}</option>}
            {(machines.length ? [['Clusters', clusters]] : [[null, clusters]]).map(([label, list]) => {
              const options = list.map((c) => <option key={c.name} value={c.name}>{c.name}{noAccount.has(c.name) ? ' (no account for you yet)' : c.mode === 'gate' ? '' : ' (from a terminal there)'}</option>)
              return label ? <optgroup key={label} label={label}>{options}</optgroup> : options
            })}
            {machines.length > 0 && (
              <optgroup label="Lab machines (no queue: it starts now)">
                {machines.map((m) => <option key={m.name} value={m.name}>{m.name}{m.lab ? ` (${m.lab})` : ''}</option>)}
              </optgroup>
            )}
          </select>
          {again && <Link to={`/submit?site=${encodeURIComponent(site)}`} className="text-brand-400 hover:underline">or a new job</Link>}
        </label>
      )}

      {data?.machines_why && !viewing && <Note>{data.machines_why}</Note>}
      {machine && !viewing && <MachineSubmit key={site} site={site} lab={machine.lab} runs={data?.machine_runs} />}

      {cluster && noAccount.has(site) && !viewing && (
        <Note>
          You have no account on {site} yet, so a job can't be sent there as you.
          {ask && <> {ask.text}{ask.to && <> <Link to={ask.to} className="font-medium text-brand-400 hover:underline">{ask.label}</Link></>}</>}
        </Note>
      )}

      {cluster && cluster.mode !== 'gate' && !noAccount.has(site) && !viewing && (
        <Step n="" title={`On ${site}, from a terminal`}>
          <p className="text-sm text-muted-foreground">
            {site} takes jobs from a terminal there, not from here. Log in to {site} and run (nomad sizes it there and asks before sending):
          </p>
          <pre className="flex items-center gap-2 rounded-md bg-muted/40 p-3 font-mono text-sm">
            {again ? `nomad submit --again ${again}` : 'nomad submit job.sh'}
            <button type="button" className="ml-auto" title="Copy" onClick={() => navigator.clipboard?.writeText(again ? `nomad submit --again ${again}` : 'nomad submit job.sh')}>
              <Copy className="h-4 w-4" aria-hidden="true" /><span className="sr-only">Copy</span>
            </button>
          </pre>
        </Step>
      )}

      {gate && !again && (
        <Step n="1" title="The script">
          <div className="flex flex-wrap gap-2 text-sm" role="tablist">
            {[[false, 'A script of mine'], [true, 'No script yet? Make one']].map(([v, label]) => (
              <button key={label} type="button" role="tab" aria-selected={making === v} onClick={() => setMaking(v)}
                      className={cn('rounded-md border px-3 py-1.5', making === v ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:bg-muted/40')}>
                {label}
              </button>
            ))}
          </div>
          {making && home && !home.error && (
            <MakeScript site={site} home={home} canSave={Boolean(cluster?.edit && editHere)}
                        onSaved={(a) => { setMaking(false); setSaved(a); setScript(a.script) }} />
          )}
          {!making && (home == null ? <Waiting what={`Asking ${site}`} /> : home.error ? <Problem>{home.error}</Problem> : (
            <fieldset disabled={busySending} className="disabled:opacity-50">
              <Picker site={site} start={home} picked={script} onPick={setScript}
                      editing={fileOpen} canMkdir={Boolean(cluster?.edit && editHere)}
                      onEdit={cluster?.edit && editHere ? (p) => { setFileSaved(null); setFileOpen(p) } : undefined} />
            </fieldset>
          ))}
          {fileOpen && (
            <div className="space-y-2 rounded-md border border-sky-500/30 p-3">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                Editing <span className="font-mono">{fileOpen}</span>
                <button type="button" onClick={() => setFileOpen(null)} className="ml-auto text-xs text-muted-foreground hover:underline">Close</button>
              </p>
              {!fileText && <Waiting what="Reading it" />}
              {fileText && !fileText.ok && <Problem>{fileText.error}</Problem>}
              {fileText?.ok && fileText.utf8 === false && (
                <Note>This file isn&apos;t UTF-8 text, so it can&apos;t be edited here without changing it where you didn&apos;t.</Note>
              )}
              {fileText?.ok && fileText.utf8 !== false && (
                <ScriptEditor key={`${fileText.path}|${fileText.sha256}`} site={site} askGate={askGate} startOpen
                              shown={{ script: fileText.path, text: fileText.text, sha256: fileText.sha256 }}
                              onClose={() => setFileOpen(null)}
                              onSaved={(a) => {
                                setFileSaved(a)
                                if (a.new) setFileOpen(a.script)
                                else setFileTick((t) => t + 1)
                              }} />
              )}
              {fileSaved?.ok && (
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CheckCircle2 className="h-3.5 w-3.5 text-green-500" aria-hidden="true" />
                  Saved {fileSaved.script}{fileSaved.kept ? ' (the text before is kept: Earlier versions)' : ''}.
                  {(fileSaved.notes || []).length ? ` ${fileSaved.notes.join('; ')}.` : ''}
                </p>
              )}
            </div>
          )}
          {script && <p className="text-sm">Chosen: <span className="font-mono">{script}</span></p>}
          {text?.ok && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">The script (what is sent)</summary>
              <pre className="mt-2 max-h-80 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{text.text}</pre>
            </details>
          )}
          {text?.ok && text.warning && <Note>{text.warning}. What is sent is the text shown here, whatever happens to the file meanwhile.</Note>}
          {text && !text.ok && <Problem>{text.error}</Problem>}
          {/* Edit the script (fix 78): where the cluster lets scripts be saved from here. */}
          {cluster?.edit && editHere && text?.ok && text.sha256 && text.utf8 === false && (
            <p className="text-xs text-muted-foreground">
              This script isn&apos;t UTF-8 text, so it can&apos;t be edited here without changing it where you
              didn&apos;t: edit it on {site}.
            </p>
          )}
          {cluster?.edit && editHere && text?.ok && text.sha256 && text.utf8 !== false && !busySending && (
            <ScriptEditor key={`${text.script}|${text.sha256}`} site={site} shown={text} askGate={askGate}
                          onSaved={(a) => {
                            setSaved(a)
                            if (a.new) setScript(a.script)
                            else setLook((l) => l + 1)
                          }} />
          )}
          {saved?.ok && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <CheckCircle2 className="h-3.5 w-3.5 text-green-500" aria-hidden="true" />
              Saved {saved.script}{saved.kept ? ' (the text before is kept: Earlier versions)' : ''}.
              {(saved.notes || []).length ? ` ${saved.notes.join('; ')}.` : ''}
            </p>
          )}
        </Step>
      )}

      {gate && (script || again) && (
        <Step n={again ? '1' : '2'} title="What it asks for">
          {!plan ? <Waiting what={wait || 'Sizing it'} /> : !plan.ok ? <Problem>{plan.error}</Problem> : (
            <Sizing site={site} plan={plan.plan} mine={mine} setMine={setMine} keep={keep} setKeep={setKeep} scratch={scratch} setScratch={setScratch} />
          )}
          {plan?.ok && text?.ok && text.sha256 && (again ? text.script : script) && !busySending && (
            <WhereItStarts site={site} script={again ? null : script} job={again || null} sha256={text.sha256} v={v}
                           chosen={String(mine.partition || '').trim()} keep={keep}
                           onUse={(p) => setMine((m) => ({ ...m, partition: p }))} />
          )}
          {again && text?.ok && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">The script it runs: <span className="font-mono">{text.script}</span> (what is sent)</summary>
              <pre className="mt-2 max-h-80 overflow-auto rounded-md bg-muted/40 p-3 text-xs">{text.text}</pre>
            </details>
          )}
          {again && text?.ok && text.warning && <Note>{text.warning}. What is sent is the text shown here.</Note>}
          {again && text && !text.ok && <Problem>{text.error}</Problem>}
        </Step>
      )}

      {/* Fix 91: the steps still to come, greyed, so the whole way is on one page. */}
      {gate && !again && !script && (
        <Step n="2" title="What it asks for" muted>
          <p className="text-sm text-muted-foreground">
            Once a script is chosen above (or made and saved), nomad sizes it here from your past runs: CPUs, memory,
            time, GPUs, and where it would start soonest. You change what you like.
          </p>
        </Step>
      )}
      {gate && !again && !plan?.ok && (
        <Step n="3" title="Submit it" muted>
          <p className="text-sm text-muted-foreground">
            Then it is sent from here, as you, as <span className="font-mono">nomad submit</span> would on {site}: it
            runs in the script&apos;s folder, and shows up under My jobs on {site} now, below.
          </p>
        </Step>
      )}

      {gate && plan?.ok && (
        <Step n={again ? '2' : '3'} title={again ? 'Send it again' : 'Submit it'}>
          <p className="text-sm text-muted-foreground">
            As you on {site}, the same as typing there: <span className="font-mono text-foreground">{command(script, again, v)}</span>
          </p>
          {!again && text?.ok && (
            <p className="text-sm text-muted-foreground">
              {startsIn(script, text.text)
                ? <>It runs in <span className="font-mono text-foreground">{startsIn(script, text.text)}</span>, the script&apos;s folder: what it writes goes there.</>
                : <>It runs where the script&apos;s own <span className="font-mono">#SBATCH --chdir</span> says.</>}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" onClick={send} disabled={!!wait || sending.current || invalid || !!sentOnce || !text?.ok || !text?.sha256}
                    className="flex items-center gap-2 rounded-md bg-brand-500 px-4 py-2 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
              <Send className="h-4 w-4" aria-hidden="true" /> {again ? 'Send it again' : 'Submit'}
            </button>
            {invalid && <span className="text-sm text-red-400">Fix the values marked above first.</span>}
            {sentOnce && (
              <button type="button" onClick={() => setSent(null)} className="text-sm text-brand-400 hover:underline">
                Send another
              </button>
            )}
          </div>
          {!text && <span className="text-sm text-muted-foreground">Reading the script…</span>}
          {text?.ok && !text.sha256 && (
            <Problem>nomad on {site} is older than 1.25.1, which sends only the very script shown here: it can't be sent from the Console until nomad there is upgraded.</Problem>
          )}
          {wait && plan && <Waiting what={wait} />}
          <Sent a={sent} onLookAgain={() => setLook((l) => l + 1)} onDetails={(job) => setFocus({ job, n: Date.now() })} />
        </Step>
      )}

      {gate && <JobsThere key={site} site={site} tick={tick} focus={focus} />}
    </div>
  )
}

export default SubmitPage

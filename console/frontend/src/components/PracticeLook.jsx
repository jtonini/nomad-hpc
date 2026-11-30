// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// A practice run's "What to look at" (fix 92, nomad 1.35.1): for each thing
// its kit says to look at, the lines that show it in this run's folder (the
// cluster's gate reads them, as the person) beside the same lines of the
// kit's recorded run, and where to read its time, memory and cores. Without
// the gate's answer (someone else's job, or the cluster can't be asked from
// here) only what the hub knows of the kit: what to look at, and its
// recorded run in a sentence.
import { FlaskConical } from 'lucide-react'
import { cn } from '@/lib/utils'
import { practiceFiles, recordedFor } from '@/lib/practice'
import { fmtSize } from '@/lib/storage'
import { binaryNow } from '@/lib/units'

// A file's size in the person's units (fix 136: these were counted in 1024s and called KB and MB).
const size = (b) => fmtSize(b, binaryNow())

function Lines({ found, folder, empty }) {
  if (!found || !found.length) return <p className="text-xs text-muted-foreground">{empty}</p>
  return (
    <div className="space-y-1">
      {found.map((f) => (
        'lines' in f ? (
          <div key={f.path} className="space-y-0.5">
            <p className="font-mono text-[11px] text-muted-foreground">{practiceFiles(f.path, folder)}</p>
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-muted/40 p-2 text-[11px] leading-snug">
              {f.lines.length ? f.lines.join('\n') : '(no line of it says so yet)'}
            </pre>
          </div>
        ) : (
          <p key={f.path} className="font-mono text-xs">{practiceFiles(f.path, folder)} <span className="text-muted-foreground">({size(f.size)})</span></p>
        )
      ))}
    </div>
  )
}

// p: the gate's practice answer ({kit, title, practice, folder, look, recorded, recorded_text}) or,
// without it, the hub's ({kit, title, practice, look: [{file, what}], recorded_text}); where: a line on
// where this page shows the job's time, memory and cores; note: why its own lines aren't shown.
export function PracticeLook({ p, where, note, className }) {
  if (!p) return null
  const fromGate = Array.isArray(p.look) && p.look.some((x) => Array.isArray(x.found))
  const rec = (i, x) => recordedFor(p, i, x)        // by position: one file can have several entries
  return (
    <div className={cn('space-y-3 rounded-md border border-amber-500/30 bg-amber-500/5 p-3', className)}>
      <p className="flex items-start gap-2 text-sm">
        <FlaskConical className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
        <span>
          {p.title && <span className="font-medium">{p.title}. </span>}
          {p.practice || 'A practice run: its results mean nothing for research, and its size says nothing about what real work needs.'}
        </span>
      </p>
      {p.error && <p className="text-xs text-muted-foreground">{p.error}</p>}
      {(p.look || []).length > 0 && (
        <div className="space-y-3">
          <h4 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">What to look at</h4>
          {p.look.map((x, i) => (
            <div key={x.file + x.what} className="space-y-1.5">
              <p className="text-xs"><span className="font-mono">{x.file}</span>: {x.what}</p>
              {fromGate && (
                <div className={cn('grid gap-2', rec(i, x) && 'md:grid-cols-2')}>
                  <div className="min-w-0 space-y-1">
                    <p className="text-[11px] text-muted-foreground">This run</p>
                    <Lines found={x.found} folder={p.folder} empty="Not there yet: has it run, and ended?" />
                  </div>
                  {rec(i, x) && (
                    <div className="min-w-0 space-y-1">
                      <p className="text-[11px] text-muted-foreground">The recorded run</p>
                      <Lines found={rec(i, x)} folder="recorded" empty="Not kept with the kit." />
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
      {p.recorded_text && <p className="text-xs text-muted-foreground">To compare: {p.recorded_text}</p>}
      {where && <p className="text-xs text-muted-foreground">{where}</p>}
    </div>
  )
}

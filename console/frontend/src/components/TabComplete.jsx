// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Tab completion for a box (nomad 1.81.1): useTabComplete(complete, setValue)
// gives the box its onKeyDown and a `clear` for its onChange; <TabChoices>
// shows, under it, the names to pick from when several fit, or why none does.
// complete(text) answers (or resolves to) { value, choices, note, error }
// (lib/complete.js). A Tab that finishes nothing moves on as usual.
import { useRef, useState } from 'react'
import { Folder } from 'lucide-react'
import { cn } from '@/lib/utils'
import { isFinishingTab } from '@/lib/complete'

const SHOWN = 24
const chip = 'inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-medium border border-border hover:bg-accent'

export function useTabComplete(complete, setValue) {
  const [shown, setShown] = useState(null)        // { choices, note, error }
  const asked = useRef(null)
  const clear = () => { asked.current = null; setShown(null) }
  const onKeyDown = (e) => {
    if (!isFinishingTab(e)) return false
    e.preventDefault()
    const v = e.currentTarget.value
    asked.current = v
    Promise.resolve(complete(v)).then((r) => {
      if (asked.current !== v) return               // typed on meanwhile
      asked.current = null
      if (r?.value != null && r.value !== v) setValue(r.value)
      setShown(r?.choices?.length > 1 || r?.note ? { choices: r.choices || [], note: r.note, error: r.error } : null)
    }, (err) => {
      if (asked.current === v) setShown({ choices: [], note: err.message, error: true })
    })
    return true
  }
  const pick = (value, input) => { setValue(value); setShown(null); input?.focus() }
  return { onKeyDown, clear, shown, pick }
}

// Under the box: the names that fit (a click puts one in), or a note.
// folders: show the folder icon. input: a ref to the box, focused after a pick.
export function TabChoices({ tab, folders, input, className }) {
  const s = tab.shown
  if (!s) return null
  return (
    <div className={cn('w-full space-y-1', className)}>
      {s.note && <p className={cn('text-xs', s.error ? 'text-red-400' : 'text-muted-foreground')} role="status">{s.note}</p>}
      {s.choices.length > 1 && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="These fit: pick one, or type on">
          {s.choices.slice(0, SHOWN).map((c) => (
            <button key={c.value} type="button" className={chip} onClick={() => tab.pick(c.value, input?.current)}>
              {folders && <Folder className="h-3 w-3 text-brand-500" aria-hidden="true" />}{c.label}
            </button>
          ))}
          {s.choices.length > SHOWN && (
            <span className="self-center text-xs text-muted-foreground">and {s.choices.length - SHOWN} more: type on</span>
          )}
        </div>
      )}
    </div>
  )
}

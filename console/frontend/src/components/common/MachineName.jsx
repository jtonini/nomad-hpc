import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'

// What each machine is (fix 65): nomad.toml's [console.machines] notes (and
// storage servers' [console.storage] notes), for the machines the caller
// sees named. Kept for the pages that ask (asked again after half a minute);
// names are compared without case.
export function useMachineNotes() {
  const { data } = useApi('/v1/machines')
  const notes = data?.notes || {}
  return (name) => (name ? notes[String(name).trim().toLowerCase()] || '' : '')
}

// A machine's name, with what it is on hover (a dotted underline says there
// is something to read) and, with `under`, as a short line beneath it --
// where a hover can't be had, as on a phone, or where it matters at a glance.
// `also`: other names it goes by (a storage server's address and its name).
export function MachineName({ name, shown, also = [], under = false, className, labelClassName }) {
  const noteOf = useMachineNotes()
  const note = [name, ...also].map(noteOf).find(Boolean) || ''
  const label = shown ?? name
  if (!note) return <span className={className}><span className={labelClassName}>{label}</span></span>
  return (
    <span className={className} title={note}>
      <span className={cn('underline decoration-dotted decoration-muted-foreground/60 underline-offset-2', labelClassName)}>{label}</span>
      {under && <span className="block whitespace-normal text-[11px] font-normal leading-snug text-muted-foreground">{note}</span>}
    </span>
  )
}

// What a machine is, as a line of its own (under a name shown elsewhere).
export function MachineNote({ name, also = [], className }) {
  const noteOf = useMachineNotes()
  const note = [name, ...also].map(noteOf).find(Boolean)
  return note ? <div className={className || 'text-[11px] leading-snug text-muted-foreground'}>{note}</div> : null
}

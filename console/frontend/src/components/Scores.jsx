import { TrendingDown, TrendingUp, Minus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { InfoTip } from '@/components/common/InfoTip'

// Shared by Trajectory and Group Reports so a score looks the same wherever
// it appears. Scores run 0-100 (points, not percentages).

export const DIM_NAMES = { cpu: 'CPU', memory: 'Memory', time: 'Time limit', io: 'I/O', gpu: 'GPU' }
export const DIM_COLORS = {
  cpu: '#ef4444', memory: '#a855f7', time: '#3b82f6', io: '#22c55e', gpu: '#f59e0b',
}
export const DIM_ORDER = ['cpu', 'memory', 'time', 'io', 'gpu']
// What a job holds that keeps others waiting, first wherever scores are listed (fix 114, 121).
export const MAIN_DIMS = ['cpu', 'memory', 'gpu']

// The same bands nomad uses for proficiency levels.
export function scoreLevel(s) {
  if (s == null) return null
  if (s >= 85) return 'Excellent'
  if (s >= 65) return 'Good'
  if (s >= 40) return 'Developing'
  return 'Needs work'
}

const LEVEL_TEXT = {
  Excellent: 'text-emerald-400',
  Good: 'text-brand-400',
  Developing: 'text-amber-400',
  'Needs work': 'text-red-400',
}
const LEVEL_BAR = {
  Excellent: 'bg-emerald-500',
  Good: 'bg-brand-500',
  Developing: 'bg-amber-500',
  'Needs work': 'bg-red-500',
}

export function Score({ value, className, suffix = true }) {
  if (value == null) return <span className={cn('text-muted-foreground', className)}>{'—'}</span>
  return (
    <span className={cn('font-medium tabular-nums', LEVEL_TEXT[scoreLevel(value)], className)}>
      {Math.round(value)}
      {suffix && <span className="text-[0.75em] text-muted-foreground font-normal">/100</span>}
    </span>
  )
}

// change: its move from the first week with measured jobs to the last (fix
// 121: How I'm doing shows it beside each score); left out, nothing.
export function ScoreBar({ label, value, note, help, change }) {
  const level = scoreLevel(value)
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between text-sm">
        <span className="inline-flex items-center gap-1">
          {label}
          {help && <InfoTip label={`What ${label} measures`}>{help}</InfoTip>}
        </span>
        <span className="flex items-baseline gap-2">
          {note && <span className="text-[11px] text-muted-foreground">{note}</span>}
          {change !== undefined && <Change value={change} />}
          <Score value={value} />
        </span>
      </div>
      <div className="h-2 rounded-full bg-muted overflow-hidden">
        <div className={cn('h-full rounded-full', LEVEL_BAR[level] || 'bg-muted')}
             style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%` }} />
      </div>
    </div>
  )
}

// A change of more than five points either way is a direction; less is noise.
export function Change({ value, className }) {
  if (value == null) {
    return <span className={cn('text-xs text-muted-foreground', className)}
                 title="Needs measured jobs in at least two different weeks">{'—'}</span>
  }
  const Icon = value > 5 ? TrendingUp : value < -5 ? TrendingDown : Minus
  const color = value > 5 ? 'text-emerald-400' : value < -5 ? 'text-red-400' : 'text-muted-foreground'
  return (
    <span className={cn('inline-flex items-center gap-1 text-xs font-medium tabular-nums', color, className)}>
      <Icon className="h-3.5 w-3.5" />
      {value > 0 ? '+' : ''}{Math.round(value)}
    </span>
  )
}

export function changeWords(value) {
  if (value == null) return 'Not enough weeks to compare yet'
  if (value > 5) return `Improving (+${Math.round(value)})`
  if (value < -5) return `Declining (${Math.round(value)})`
  return 'Steady'
}

export function day(iso) {
  return iso ? iso.split('T')[0] : ''
}

export function plural(n, word, many = `${word}s`) {
  return `${n.toLocaleString()} ${n === 1 ? word : many}`
}

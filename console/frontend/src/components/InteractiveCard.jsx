import { Moon, Server, Layers } from 'lucide-react'
import { InfoTip } from '@/components/common/InfoTip'
import { INTERACTIVE_HELP } from '@/lib/help'

// Your own RStudio and Jupyter sessions over the last week (fix 41): one line
// of figures, the trend, and at most two tips -- only those that apply.

const SHOWN = 2

function hours(h) {
  if (h == null) return '—'
  if (h < 1) return `${Math.round(h * 60)} min`
  return `${h < 10 ? h.toFixed(1).replace(/\.0$/, '') : Math.round(h)} h`
}

function day(iso) {
  const d = new Date(`${iso}T12:00:00`)
  return Number.isNaN(d.getTime()) ? iso
    : d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
}

function Tip({ tip, closeHours }) {
  if (tip.kind === 'overnight') {
    return (
      <TipRow icon={Moon} title={`Left open overnight, idle, on ${tip.nights} of the last 7 nights`}>
        A session left open holds memory on the shared server while nobody uses it. When you
        finish, stop your server (Jupyter: File → Hub Control Panel → Stop My Server; RStudio:
        Quit Session).
        {closeHours ? ` Idle notebooks are closed after ${closeHours} hours, so save your work.` : ''}
      </TipRow>
    )
  }
  if (tip.kind === 'long') {
    return (
      <TipRow icon={Server}
              title={`${day(tip.day)}: computing for ${tip.hours} hours straight from ${tip.start}`}>
        Long computations run better as batch jobs on the cluster: they keep going when you close
        your browser, and the shared server stays quick for everyone else. Ask us if you'd like
        help turning a notebook into a job.
      </TipRow>
    )
  }
  if (tip.kind === 'kernels') {
    return (
      <TipRow icon={Layers}
              title={`${tip.count} notebook kernels opened this week, idle ${tip.idle_pct}% of the time`}>
        Each kernel keeps its memory until it is shut down, even when you close its tab. Shut down
        the ones you are not using: Kernel → Shut Down Kernel, or the Running panel on the left.
      </TipRow>
    )
  }
  return null
}

function TipRow({ icon: Icon, title, children }) {
  return (
    <div className="flex gap-3 rounded-md border border-amber-500/30 bg-amber-500/5 p-3">
      <Icon className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" aria-hidden="true" />
      <div>
        <p className="text-sm font-medium">{title}</p>
        <p className="mt-1 text-sm text-muted-foreground">{children}</p>
      </div>
    </div>
  )
}

function Figure({ label, value, sub }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-xl font-semibold">{value}</p>
      {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
    </div>
  )
}

export function InteractiveCard({ data }) {
  if (!data) return null
  const kinds = Object.entries(data.by_kind || {})
  const tips = (data.tips || []).slice(0, SHOWN)
  const trend = data.idle_pct != null && data.previous_idle_pct != null
    ? `${data.previous_idle_pct}% the week before` : null
  return (
    <div className="rounded-lg border border-border bg-card p-4 space-y-4">
      <h2 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
        RStudio and Jupyter · last {data.window_days} days
        {data.sites?.length ? <span className="normal-case tracking-normal"> · {data.sites.join(', ')}</span> : null}
        <span className="ml-1 inline-block align-middle">
          <InfoTip label="What these figures mean">{INTERACTIVE_HELP}</InfoTip>
        </span>
      </h2>
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Figure label="Open" value={hours(data.open_hours)}
                sub={kinds.length > 1 ? kinds.map(([k, h]) => `${k} ${hours(h)}`).join(' · ') : null} />
        <Figure label="Computing" value={hours(data.busy_hours)} />
        <Figure label="Idle" value={data.idle_pct != null ? `${data.idle_pct}%` : '—'} sub={trend} />
        <Figure label="Most memory at once" value={data.peak_gb != null ? `${data.peak_gb} GB` : '—'} />
      </div>
      {tips.length > 0 ? (
        <div className="space-y-2">
          {tips.map((t) => <Tip key={t.kind} tip={t} closeHours={data.idle_close_hours} />)}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          Nothing to change: no sessions left idle overnight, no long computations, no pile of idle
          kernels this week.
        </p>
      )}
    </div>
  )
}

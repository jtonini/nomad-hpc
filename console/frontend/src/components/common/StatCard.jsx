import { cn } from '@/lib/utils'

export function StatCard({ label, value, sub, icon: Icon, accent, className }) {
  return (
    <div
      className={cn(
        'rounded-lg border border-border bg-card p-4 flex flex-col gap-1',
        className
      )}
    >
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wider">
          {label}
        </span>
        {Icon && (
          <Icon
            className={cn('h-4 w-4', accent ? `text-${accent}` : 'text-muted-foreground')}
          />
        )}
      </div>
      <span className="text-2xl font-semibold tracking-tight">{value}</span>
      {sub && <span className="text-xs text-muted-foreground">{sub}</span>}
    </div>
  )
}

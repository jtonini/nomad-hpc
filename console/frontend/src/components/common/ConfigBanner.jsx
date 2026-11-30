import { AlertTriangle } from 'lucide-react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { useApi } from '@/hooks/useApi'

// nomad.toml can't be read: it is not used at all, so no PI, lab or storage
// name applies until it is fixed. Staff are told which file and line; anyone
// else only that lab pages are unavailable for now.
export function ConfigBanner() {
  const w = useWords()
  // Checked again every minute: the banner goes once the file is fixed.
  const { data } = useApi('/diagnostics/scope?brief=1', { refreshInterval: 60000 })
  const problem = data?.config_problem
  if (data?.staff && problem) {
    return (
      <div className="mx-6 mt-4 flex gap-3 rounded-md border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
        <div>
          <p className="font-medium text-red-400">
            nomad.toml can't be read, so none of it applies: nobody is a PI here, and no lab or storage name is shown.
          </p>
          <p className="mt-1 text-muted-foreground">
            <span className="font-mono">{problem.path}</span>, {problem.short}.
            On this machine, <span className="font-mono">nomad config check</span> shows the line.
          </p>
        </div>
      </div>
    )
  }
  if (data && !data.staff && data.settings_unavailable) {
    return (
      <div className="mx-6 mt-4 flex gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <p className="text-muted-foreground">
          Lab pages are unavailable for the moment: NØMAÐ's settings can't be read. {cap(w.staff)} see the details.
        </p>
      </div>
    )
  }
  return null
}

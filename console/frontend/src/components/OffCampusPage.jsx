// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// Settings → Off-campus page (admins). Where the Console is reachable only on
// the campus network and its VPN, someone outside gets the browser's "can't
// be reached" error. IT can give the Console's name a public address that
// serves this page instead; the Console builds it from nomad.toml
// ([console.branding] and [console.offcampus]) as one self-contained file.
import { useCallback, useEffect, useState } from 'react'
import { Download, Loader2, RefreshCw } from 'lucide-react'

const EXAMPLE = `[console.offcampus]
network = "the Example University network"
vpn = "the University VPN"
steps = [
  { title = "Connect to the VPN", text = "Open the VPN app, connect to **vpn.example.edu** and sign in." },
  { title = "Approve the second factor", text = "Approve the prompt on your phone." },
]
links = [
  { text = "Connecting to the VPN", url = "https://help.example.edu/vpn" },
  { text = "Installing the VPN app", url = "https://help.example.edu/vpn-install" },
]
note = "The VPN is for students, faculty and staff."`

export function OffCampusPage() {
  const [page, setPage] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(() => {
    setLoading(true)
    fetch('/api/branding/offcampus')
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.text()
      })
      .then((t) => { setPage(t); setError(null) })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])

  const download = () => {
    if (!page) return
    const url = URL.createObjectURL(new Blob([page], { type: 'text/html' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'nomad-offcampus.html'
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-border bg-card p-6 space-y-3">
        <h3 className="text-sm font-medium">Off-campus page</h3>
        <p className="text-sm text-muted-foreground">
          If the Console is reachable only on campus and through the VPN, someone off campus gets
          the browser's "can't be reached" error. Your IT group can give the Console's name a
          public address that shows this page instead: a public DNS record pointing to one of their
          web servers, which serves this file over HTTPS for every path. Inside the network, and on
          the VPN, the name keeps pointing here.
        </p>
        <p className="text-sm text-muted-foreground">
          It is one self-contained file, with no script and nothing loaded from elsewhere. The
          logo and names come from <span className="font-mono">[console.branding]</span> in
          nomad.toml (as on the sign-in page), and the VPN steps and links from{' '}
          <span className="font-mono">[console.offcampus]</span>. After editing nomad.toml, refresh
          the preview.
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <button type="button" onClick={download} disabled={!page}
                  className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-50">
            <Download className="h-4 w-4" /> Download
          </button>
          <button type="button" onClick={load}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">
            <RefreshCw className="h-4 w-4" /> Refresh preview
          </button>
        </div>
        <details className="text-sm">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            What [console.offcampus] takes
          </summary>
          <pre className="mt-2 overflow-x-auto rounded-md border border-border bg-muted/40 p-3 text-xs">{EXAMPLE}</pre>
          <p className="mt-2 text-xs text-muted-foreground">
            All optional. Without steps the page says to connect to the VPN with one's usual
            account; "Come back here and reload" is always the last step. The first link is a
            button, the others are listed under it. **text** in a step is set in bold.
          </p>
        </details>
      </div>

      <div className="rounded-lg border border-border bg-card overflow-hidden">
        <div className="px-4 py-2 border-b border-border text-xs text-muted-foreground">
          Preview: the page follows the light or dark setting of each visitor's device, as it does yours here
        </div>
        {loading ? (
          <div className="flex items-center justify-center h-40 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /></div>
        ) : error ? (
          <p className="p-6 text-sm text-destructive">The page could not be built ({error}).</p>
        ) : (
          // sandbox="": the preview can't run anything or follow its links
          // inside the Console.
          <iframe title="Off-campus page preview" sandbox="" srcDoc={page}
                  className="block w-full h-[980px]" />
        )}
      </div>
    </div>
  )
}

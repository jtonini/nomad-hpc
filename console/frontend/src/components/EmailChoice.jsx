// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// "Email me about my own use" (fix 96, nomad 1.39): the weekly email nomad
// sends each person with something new on this page. On by default; the
// person's own choice, kept by nomad. Read only under View as.
import { useEffect, useState } from 'react'
import { Mail } from 'lucide-react'
import { useApi } from '@/hooks/useApi'
import { viewingAs } from '@/lib/session'
import { choiceWords } from '@/lib/emailChoice'

export function EmailChoice() {
  const { data } = useApi('/notices/me')
  const [on, setOn] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  useEffect(() => { if (data?.available) setOn(Boolean(data.on)) }, [data])
  if (!data?.available || on === null) return null
  const readOnly = Boolean(viewingAs())

  const change = async () => {
    setSaving(true); setError(null)
    try {
      const res = await fetch('/api/notices/me', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on: !on }),
      })
      const got = await res.json().catch(() => ({}))
      if (!res.ok) setError(typeof got.detail === 'string' ? got.detail : `Not kept (HTTP ${res.status}).`)
      else setOn(Boolean(got.on))
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const words = choiceWords({ ...data, on })
  return (
    <section aria-labelledby="email-choice" className="rounded-lg border border-border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2">
          <Mail className="mt-0.5 h-4 w-4 shrink-0 text-brand-500" aria-hidden="true" />
          <div>
            <h2 id="email-choice" className="text-sm font-medium">Email me about my own use</h2>
            <p className="text-sm text-muted-foreground">{words.what}</p>
            {words.note && <p className="text-xs text-muted-foreground">{words.note}</p>}
          </div>
        </div>
        <button type="button" role="switch" aria-checked={on} aria-labelledby="email-choice"
                disabled={saving || readOnly} onClick={change}
                title={readOnly ? 'Viewing as someone is read only.' : undefined}
                className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${on ? 'bg-brand-500' : 'bg-muted'}`}>
          <span className={`inline-block h-5 w-5 rounded-full bg-background shadow transition-transform ${on ? 'translate-x-5' : 'translate-x-0.5'}`} />
          <span className="sr-only">{on ? 'On' : 'Off'}</span>
        </button>
      </div>
      {error && <p className="mt-2 text-xs text-destructive">{error}</p>}
    </section>
  )
}

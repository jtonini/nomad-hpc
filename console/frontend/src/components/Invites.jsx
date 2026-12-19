// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// Settings > People: inviting someone to set their own password (fix 151).
// The administrator types a username; the Console makes a one-time link,
// shown once here, to send however they like. The person sets their own
// password with it, within a week. Open invitations can be withdrawn.
import { useEffect, useState } from 'react'
import { Check, Copy, Link2 } from 'lucide-react'
import { InfoTip } from '@/components/common/InfoTip'
import { inviteLink, inviteMessage, untilWords } from '@/lib/invites'
import { BASE } from '@/lib/base'

const ROLES = ['viewer', 'operator', 'admin']

export function Invites({ onChanged }) {
  const [name, setName] = useState('')
  const [role, setRole] = useState('viewer')
  const [made, setMade] = useState(null)
  const [open, setOpen] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  const load = () => fetch('/api/auth/invites')
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then((d) => setOpen((d.invites || []).filter((x) => x.open)))
    .catch(() => setOpen([]))
  useEffect(() => { load() }, [])

  const invite = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setCopied(false)
    try {
      const r = await fetch('/api/auth/invites', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: name.trim(), role }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
      const link = inviteLink(window.location.origin + BASE, d.token)
      setMade({ ...d, link, until: untilWords(d.expires) })
      setName('')
      load()
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const withdraw = async (who) => {
    if (!window.confirm(`Withdraw ${who}'s invitation? Their link stops working.`)) return
    const r = await fetch(`/api/auth/invites/${encodeURIComponent(who)}`, { method: 'DELETE' })
    if (!r.ok) {
      const d = await r.json().catch(() => ({}))
      setError(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
    }
    if (made?.username === who) setMade(null)
    load()
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(inviteMessage(made.username, made.link, made.until))
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  return (
    <section aria-labelledby="invite" className="space-y-3 border-t border-border pt-4">
      <h4 id="invite" className="text-sm font-medium flex items-center gap-1.5">
        Invite someone
        <InfoTip label="How invitations work">
          For people who don&apos;t sign in with a university account. The link lets them set
          their own password, once, within a week; nobody else ever knows it. Send it however
          you like: anyone holding it can use it until then, so withdraw it if it goes astray.
          Give their username on the clusters and lab machines: what they see as theirs is
          the work run under that name.
        </InfoTip>
      </h4>
      <form onSubmit={invite} className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-muted-foreground">
          Username
          <input value={name} onChange={(e) => setName(e.target.value)} required autoComplete="off"
                 className="mt-1 block w-44 rounded border border-border bg-background px-2 py-1 text-sm text-foreground" />
        </label>
        <label className="text-xs text-muted-foreground">
          Role
          <select value={role} onChange={(e) => setRole(e.target.value)}
                  className="mt-1 block rounded border border-border bg-background px-2 py-1 text-sm text-foreground">
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <button type="submit" disabled={busy || !name.trim()}
                className="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50">
          <Link2 className="h-3.5 w-3.5" aria-hidden="true" /> Make a link
        </button>
      </form>
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      {made && (
        <div className="space-y-2 rounded-md border border-border bg-muted/30 p-3 text-xs" role="status">
          <p>
            {made.replaced ? 'A new link for ' : 'A link for '}<b>{made.username}</b> ({made.role}), {made.until}.
            It is shown only now: copy it before leaving this page.
            {made.replaced && ' Their earlier link no longer works.'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded bg-background px-2 py-1">{made.link}</code>
            <button type="button" onClick={copy}
                    className="flex items-center gap-1 rounded border border-border px-2 py-1 hover:bg-accent">
              {copied ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
              {copied ? 'Copied, with a line to send' : 'Copy, with a line to send'}
            </button>
          </div>
        </div>
      )}
      {open.length > 0 && (
        <ul className="divide-y divide-border rounded-md border border-border text-xs">
          {open.map((x) => (
            <li key={x.username} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
              <span className="font-medium">{x.username}</span>
              <span className="text-muted-foreground">{x.role} · invited by {x.by} · {untilWords(x.expires)}</span>
              <button type="button" onClick={() => withdraw(x.username)}
                      className="ml-auto rounded border border-border px-2 py-0.5 hover:bg-accent">Withdraw</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

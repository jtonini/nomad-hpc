// Editing a job script on a cluster (fix 78, nomad 1.25.3): the text shown,
// changed here, saved as you over the very text you opened (refused if it
// changed meanwhile) or as a new file next to it (never over one that is
// there). The text before is kept on the cluster: Earlier versions puts one
// back in the editor. Only where the cluster lets scripts be saved from
// here; saving asks you to say it is you (your password again; a campus
// sign-in again only where the site says it asks for it) at most every 15
// minutes. What you type is kept in this tab, for you and this script, until
// it is saved or dropped (lib/drafts.js): leaving the page, being signed out
// for being away, or a sign-in to confirm loses nothing. Fix 81: `fresh`, a
// script nomad made (from a template) that isn't on the cluster yet: saved
// only as a new file, under the name shown (changeable), never over one.
import { useEffect, useMemo, useRef, useState } from 'react'
import { History, Pencil, Save, FilePlus2, X, Loader2, KeyRound } from 'lucide-react'
import { noteSession } from '@/lib/sessionKeeper'
import { dropDraft, keepDraft, readDraft } from '@/lib/drafts'

const AFTER_SIGNIN = 'nomad_after_signin'
const NAME = /^[A-Za-z0-9_+-][A-Za-z0-9._+-]{0,200}$/

const folderOf = (p) => p.replace(/\/[^/]*$/, '') || '/'
const nextName = (p) => {
  const base = p.split('/').pop() || 'job.sh'
  const m = base.match(/^(.*?)(\.[^.]*)?$/)
  return `${m[1]}-2${m[2] || ''}`
}

// Saying it is you again (fix 78); My files' too (fix 135: ``action``, where a campus sign-in comes back to, ``back``).
export function Confirm({ how, why, onDone, onCancel, site, path, action = 'Confirm and save', back = null, backNote = null }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const res = await fetch('/api/auth/confirm', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Nomad-Reads': '1' },
        body: JSON.stringify({ password }),
      })
      const d = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${res.status}`)
      localStorage.setItem('nomad_token', d.token)
      noteSession(d.session)
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
      setPassword('')
    }
  }
  const signInAgain = () => {
    // Back here after the campus sign-in, with what you typed (kept in this tab).
    try {
      sessionStorage.setItem(AFTER_SIGNIN, back || `/submit?site=${encodeURIComponent(site)}&script=${encodeURIComponent(path)}`)
    } catch { /* home then */ }
    const state = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
    sessionStorage.setItem('nomad_sso_state', state)
    window.location.assign(`/api/auth/sso/start?state=${state}`)
  }
  return (
    <div role="dialog" aria-label="Confirm it's you" className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
      <p className="flex items-center gap-2"><KeyRound className="h-4 w-4 text-amber-400" aria-hidden="true" />{why}</p>
      {how === 'password' ? (
        <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
          <input type="password" autoComplete="current-password" autoFocus value={password}
                 onChange={(e) => setPassword(e.target.value)} placeholder="Your password"
                 className="w-56 rounded-md border border-border bg-background px-2 py-1 text-sm" />
          <button type="submit" disabled={busy || !password}
                  className="rounded-md bg-brand-500 px-3 py-1 text-xs font-medium text-white disabled:opacity-50">
            {busy ? 'Checking…' : action}
          </button>
          <button type="button" onClick={onCancel} className="text-xs text-muted-foreground hover:underline">Cancel</button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={signInAgain}
                  className="rounded-md bg-brand-500 px-3 py-1 text-xs font-medium text-white">Sign in again</button>
          <span className="text-xs text-muted-foreground">{backNote || `You come back here, with your changes to ${path.split('/').pop()}.`}</span>
          <button type="button" onClick={onCancel} className="text-xs text-muted-foreground hover:underline">Cancel</button>
        </div>
      )}
      {error && <p className="text-xs text-red-400">{error}</p>}
    </div>
  )
}

// A made script has no sha256 on the cluster yet: its draft is kept under a key of its own (never
// a file's: the name offered could be one that is there) and against its own text (the day it was
// made aside), so one made for another version or program under the same name isn't brought back.
function textKey(text) {
  const t = text.replace(/ on \d{4}-\d{2}-\d{2}, for /, ' for ')
  let h = 5381
  for (let i = 0; i < t.length; i += 1) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0
  return `made:${t.length}.${h.toString(16)}`
}

export function ScriptEditor({ site, shown, askGate, onSaved, startOpen = false, onClose, fresh = false }) {
  const path = shown.script
  const base = fresh ? textKey(shown.text) : shown.sha256
  const key = fresh ? `made:${path}` : path          // the draft's key
  const restored = useMemo(() => {
    const d = readDraft(site, key)
    return fresh && d && d.sha !== base ? null : d
  }, [site, key, fresh, base])
  const [open, setOpen] = useState(Boolean(restored) || startOpen || fresh)
  const [draft, setDraft] = useState(restored?.text ?? shown.text)
  const [asNew, setAsNew] = useState(fresh || (restored?.asNew ?? false))
  const [name, setName] = useState(restored?.name ?? (fresh ? (path.split('/').pop() || 'job.sh') : nextName(path)))
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [confirm, setConfirm] = useState(null)       // { how, why } when asked to say it is you
  const [kept, setKept] = useState(null)             // earlier versions
  // The text the change is made over: the one shown now. Changes kept from
  // before the script changed on the cluster are said (what is there now is
  // kept under Earlier versions when they are saved over it).
  const stale = Boolean(restored && restored.sha !== base)
  const changed = draft !== shown.text || asNew
  const latest = useRef({})
  latest.current = { draft, asNew, name }

  // What you type stays in this tab until it is saved (a sign-out loses nothing).
  useEffect(() => {
    if (!open) return
    if (draft === shown.text && (!asNew || fresh)) { dropDraft(site, key); return }
    keepDraft({ site, path: key, sha: base, text: draft, asNew, name })
  }, [open, draft, asNew, name, site, key, base, shown.text, fresh])

  useEffect(() => {
    if (!open || !changed) return undefined
    const warn = (e) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [open, changed])

  const save = async () => {
    const { draft: text, asNew: isNew, name: n } = latest.current
    if (isNew && !NAME.test(n)) { setError('A file name: letters, digits and . _ + - (not starting with a dot).'); return }
    setBusy('Saving')
    setError(null)
    const body = isNew ? { site, op: 'save', script: `${folderOf(path)}/${n}`, new: true, text }
      : { site, op: 'save', script: path, sha256: base, text }
    const a = await askGate(body, (s) => setBusy(`Saving (${s} s)`))
    setBusy(null)
    if (a.confirm) { setConfirm({ how: a.confirm, why: a.error }); return }
    if (!a.ok) { setError(a.error); return }
    dropDraft(site, key)
    setOpen(false)
    setConfirm(null)
    onSaved(a)
  }
  const earlier = async () => {
    setKept({ loading: true })
    const a = await askGate({ site, op: 'versions', script: path })
    setKept(a.ok ? { list: a.versions || [] } : { error: a.error })
  }
  const recall = async (id) => {
    setBusy('Fetching that version')
    const a = await askGate({ site, op: 'recall', script: path, id })
    setBusy(null)
    if (a.ok) { setDraft(a.text); setKept(null) } else setError(a.error)
  }

  if (!open) {
    return (
      <button type="button" onClick={() => { setOpen(true); setDraft(shown.text) }}
              className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted/40">
        <Pencil className="h-3.5 w-3.5" aria-hidden="true" /> Edit the script
      </button>
    )
  }
  return (
    <div className="space-y-2">
      {restored && draft === restored.text && (
        <p className="text-xs text-muted-foreground">Your unsaved changes are back. Save them, or Cancel to drop them.</p>
      )}
      {stale && !asNew && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-xs">
          {path.split('/').pop()} changed on {site} after you began these changes. Saving puts your text in its
          place; what is there now is kept, under Earlier versions. Or Cancel, and begin again from it.
        </p>
      )}
      <textarea value={draft} onChange={(e) => setDraft(e.target.value)} spellCheck={false} aria-label={`The text of ${path}`}
                className="h-80 w-full rounded-md border border-border bg-muted/30 p-3 font-mono text-xs leading-relaxed" />
      <div className="flex flex-wrap items-center gap-3 text-xs">
        {fresh ? <span className="text-muted-foreground">Saved as</span> : (
          <label className="inline-flex items-center gap-1.5">
            <input type="checkbox" checked={asNew} onChange={(e) => setAsNew(e.target.checked)} />
            Save as a new file
          </label>
        )}
        {asNew && (
          <span className="inline-flex items-center gap-1">
            <span className="text-muted-foreground">{folderOf(path)}/</span>
            <input value={name} onChange={(e) => setName(e.target.value.trim())} aria-label="The new script's name"
                   className="w-44 rounded-md border border-border bg-background px-2 py-0.5 font-mono" />
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={save} disabled={!!busy || !changed || !!confirm}
                className="inline-flex items-center gap-1.5 rounded-md bg-brand-500 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
          {asNew ? <FilePlus2 className="h-3.5 w-3.5" aria-hidden="true" /> : <Save className="h-3.5 w-3.5" aria-hidden="true" />}
          {asNew ? `Save as ${name}` : 'Save'}
        </button>
        <button type="button" onClick={() => { dropDraft(site, key); setDraft(shown.text); setAsNew(fresh); setOpen(fresh); setError(null); setConfirm(null); onClose?.() }}
                className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:underline">
          <X className="h-3.5 w-3.5" aria-hidden="true" /> {fresh ? 'Drop it' : 'Cancel'}
        </button>
        {!fresh && (
          <button type="button" onClick={earlier} disabled={!!busy}
                  className="ml-auto inline-flex items-center gap-1 text-xs text-brand-400 hover:underline">
            <History className="h-3.5 w-3.5" aria-hidden="true" /> Earlier versions
          </button>
        )}
      </div>
      {busy && <p className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />{busy}…</p>}
      {confirm && <Confirm how={confirm.how} why={confirm.why} site={site} path={path}
                           onDone={() => { setConfirm(null); save() }} onCancel={() => setConfirm(null)} />}
      {error && <p className="text-xs text-red-400">{error}</p>}
      {kept && (
        <div className="rounded-md border border-border p-2 text-xs">
          {kept.loading ? 'Asking…' : kept.error ? <span className="text-red-400">{kept.error}</span>
            : kept.list.length === 0 ? 'No earlier versions are kept for this script (one is kept each time it is saved from here).'
              : (
                <ul className="space-y-1">
                  {kept.list.map((v) => (
                    <li key={v.id} className="flex items-center gap-2">
                      <span className="font-mono">{new Date(v.mtime * 1000).toLocaleString()}</span>
                      <span className="text-muted-foreground">{v.size} B</span>
                      <button type="button" onClick={() => recall(v.id)} className="text-brand-400 hover:underline">Put it in the editor</button>
                    </li>
                  ))}
                </ul>
              )}
        </div>
      )}
      <p className="text-[11px] text-muted-foreground">
        {fresh ? `Saved as you on ${site}, as a new file in ${folderOf(path)} (never over a file that is there).`
          : `Saved as you on ${site}, over the text shown when you opened it (if it changed on ${site} meanwhile, nothing is overwritten); the text before is kept there, under Earlier versions.`}
      </p>
    </div>
  )
}

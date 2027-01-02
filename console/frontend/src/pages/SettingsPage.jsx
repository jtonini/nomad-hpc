import ProjectHealthCard from '../components/ProjectHealthCard';
import { Fragment, useState, useEffect } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { useTheme } from '@/hooks/useTheme.jsx'
import { Settings, Monitor, Database, Palette, Sun, Moon, UserCircle, Users, Globe, Lightbulb, Boxes } from 'lucide-react'
import { Invites } from '@/components/Invites'
import { OffCampusPage } from '@/components/OffCampusPage'
import { CondoReportsPage } from '@/components/CondoReportsPage'
import { AdviceShownPage } from '@/components/AdviceShownPage'
import { InfoTip } from '@/components/common/InfoTip'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
// The same wordmark as the menu and the sign-in page (fix 46).
import wordmark from '@/assets/nomad-wordmark.webp'
import { reveal, useWide } from '@/hooks/useWide'
import { currentUser, isAdmin, isStaff, startViewAs } from '@/lib/session'

// Settings shows only what someone can actually change or needs to know.
// Earlier versions showed a database path that was not the one in use, with
// a Save button that saved nothing, and alert thresholds that were stored
// nowhere and could contradict the real ones in nomad's configuration.

export const REFRESH_KEY = 'nomad_dashboard_refresh_seconds'
export function dashboardRefreshSeconds() {
  const v = Number(localStorage.getItem(REFRESH_KEY))
  return [2, 5, 10, 30, 60].includes(v) ? v : 5
}

function Account() {
  const [me, setMe] = useState(null)
  useEffect(() => {
    fetch('/api/auth/me').then((r) => (r.ok ? r.json() : null)).then((d) => setMe(d?.user || null)).catch(() => {})
  }, [])
  const u = me || currentUser()
  const expires = me?.exp ? new Date(me.exp * 1000) : null
  return (
    <div className="rounded-lg border border-border bg-card p-6 space-y-4">
      <div>
        <h3 className="text-sm font-medium mb-1">Signed in as</h3>
        <p className="text-sm">
          <span className="font-mono">{u?.username}</span>
          <span className="ml-2 text-muted-foreground">({u?.role})</span>
        </p>
        {expires && (u?.view_as_by ? (
          <p className="mt-1 text-xs text-muted-foreground">
            You ({u.view_as_by}) are viewing as {u.username}, read only, until {expires.toLocaleTimeString()};
            then back to your own session, as Back to my view does now.
          </p>
        ) : (
          <p className="mt-1 text-xs text-muted-foreground">
            This session ends {expires.toLocaleString()}. You will be asked to sign in again then.
          </p>
        ))}
      </div>
      <div>
        <h3 className="text-sm font-medium mb-1">Password</h3>
        <p className="text-xs text-muted-foreground">
          If you sign in with your university account, your password is managed by the
          university and is never stored here. Change it the way you normally would.
        </p>
      </div>
      <div>
        <h3 className="text-sm font-medium mb-1">What you can see</h3>
        <p className="text-xs text-muted-foreground">
          {isStaff(u)
            ? 'The whole installation: every cluster, group and user.'
            : 'Your own jobs, sessions and recommendations, plus cluster-wide figures that name no one.'}
        </p>
      </div>
    </div>
  )
}

function DataSource() {
  const [active, setActive] = useState(null)
  useEffect(() => {
    fetch('/api/clusters/active').then((r) => (r.ok ? r.json() : null)).then(setActive).catch(() => {})
  }, [])
  return (
    <div className="rounded-lg border border-border bg-card p-6 space-y-4">
      <div>
        <h3 className="text-sm font-medium mb-1">Database in use</h3>
        <p className="text-xs text-muted-foreground mb-3">
          Read from the running Console. It is set in the Console's environment on the
          server, not here, so it cannot be changed from this page.
        </p>
        {active ? (
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-sm">
            {Object.entries(active).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted-foreground">{k.replace(/_/g, ' ')}</dt>
                <dd className="font-mono text-xs break-all self-center">{String(v)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-xs text-muted-foreground">Could not read the active database.</p>
        )}
      </div>
    </div>
  )
}

// Who can sign in and as what. Roles are kept in nomad.toml ([console.roles])
// for the people it names, and in the Console's own records for the rest
// (fix 58); a change here goes into the file, so it stays. A person appears
// after their first sign-in, or when the file names them. "PI" is not a
// role: it is a viewer who leads a lab in nomad.toml, shown beside the role;
// so is a lab's research assistant (fix 59).
const ROLES = ['viewer', 'operator', 'admin']

function People() {
  const w = useWords()
  const [people, setPeople] = useState(null)
  const [file, setFile] = useState({ path: null, error: null, kept: false, note: null })
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(null)
  const [busy, setBusy] = useState(null)
  const me = currentUser()?.username
  // 1.98.0: anyone with an account on the clusters, by their username
  const [q, setQ] = useState('')
  const [found, setFound] = useState(null)
  const [asked, setAsked] = useState(0)
  const needle = q.trim().toLowerCase()
  const searching = needle.length >= 2
  useEffect(() => {
    if (!searching) { setFound(null); return undefined }
    let live = true
    setFound(null)
    const t = setTimeout(() => {
      fetch(`/api/auth/users/search?q=${encodeURIComponent(needle)}`)
        .then((r) => r.json().then((d) => (r.ok ? d : Promise.reject(new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)))))
        .then((d) => { if (live) setFound({ people: d.people || [], more: Boolean(d.more), q: d.q || needle }) })
        .catch((e) => { if (live) setFound({ error: e.message }) })
    }, 250)
    return () => { live = false; clearTimeout(t) }
  }, [needle, searching, asked])
  const load = () => fetch('/api/auth/users')
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then((d) => {
      setPeople(d.users || [])
      setFile({ path: d.roles_file, error: d.roles_file_error, kept: d.roles_kept, note: d.roles_note })
      setError(null)
    })
    .catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  const change = async (name, role) => {
    const what = role === 'admin' ? 'an admin (everything, including settings and actions)'
      : role === 'operator' ? 'an operator (sees everything, changes nothing)'
      : 'a viewer (their own work; a PI also sees their lab)'
    if (!window.confirm(`Make ${name} ${what}?`)) return
    setBusy(name)
    setSaved(null)
    try {
      const r = await fetch(`/api/auth/users/${encodeURIComponent(name)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`)
      setSaved(d.file
        ? `${name} is ${d.role === 'admin' || d.role === 'operator' ? `an ${d.role}` : 'a viewer'}: saved in ${d.file}`
          + (d.backup ? ` (the file as it was: ${d.backup})` : '') + '.'
        : `${name} is ${d.role === 'admin' || d.role === 'operator' ? `an ${d.role}` : 'a viewer'}: saved in the Console's own records.`)
      setError(null)
      await load()
      if (searching) setAsked((n) => n + 1)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  // One table for everyone listed, or for those the search found (with the
  // clusters they are on, and the labs they are in).
  const table = (list, search) => (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-xs text-muted-foreground border-b border-border">
          <th className="text-left font-medium py-2">{cap(w.username)}</th>
          <th className="text-left font-medium py-2">Role</th>
          <th className="text-left font-medium py-2">{search ? 'Labs' : 'PI of'}</th>
          {search && <th className="text-left font-medium py-2">Clusters</th>}
          <th className="text-left font-medium py-2">Signs in with</th>
          <th className="py-2"><span className="sr-only">View as</span></th>
        </tr>
      </thead>
      <tbody>
        {list.map((u) => {
          // a role for someone who hasn't signed in goes into nomad.toml, so it needs one that reads
          const locked = busy === u.username || (Boolean(file.error) && u.source !== 'local')
            || (u.signed_in === false && !file.path)
          const labs = [...(u.labs || []).map((l) => (search ? `${l} (PI)` : l)),
            ...(u.assists || []).map((l) => `${l} (research assistant)`),
            ...(search ? (u.member_of || []).filter((l) => !(u.labs || []).includes(l) && !(u.assists || []).includes(l)) : [])]
          return (
            <tr key={u.username} className="border-b border-border last:border-0">
              <td className="py-2 font-medium">
                {u.username}{u.username === me && <span className="text-xs text-muted-foreground"> (you)</span>}
                {u.signed_in === false && <div className="text-xs font-normal text-muted-foreground">hasn't signed in yet</div>}
                {u.no_account && <div className="text-xs font-normal text-amber-700 dark:text-amber-300">in a group, but no account where it lives</div>}
              </td>
              <td className="py-2">
                <select
                  value={u.role}
                  disabled={locked}
                  onChange={(e) => change(u.username, e.target.value)}
                  aria-label={`Role of ${u.username}`}
                  title={u.signed_in === false && !file.path ? 'No nomad.toml to keep it in: they get the usual role at their first sign-in' : undefined}
                  className="rounded border border-border bg-background px-2 py-1 text-xs"
                >
                  {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
                {u.role_from === 'nomad.toml' && (
                  <span className="ml-1.5 text-[12px] text-muted-foreground" title="Set in nomad.toml's [console.roles]">nomad.toml</span>
                )}
                {u.role_from === 'first sign-in' && (
                  <span className="ml-1.5 text-[12px] text-muted-foreground" title="What their first sign-in would give them, unless the Console is set otherwise">at first sign-in</span>
                )}
              </td>
              <td className="py-2 text-xs text-muted-foreground">{labs.join(', ') || '\u2014'}</td>
              {search && <td className="py-2 text-xs text-muted-foreground">{(u.clusters || []).join(', ') || '\u2014'}</td>}
              <td className="py-2 text-xs text-muted-foreground">
                {u.signed_in === false ? '\u2014' : u.source === 'local' ? 'Console password' : u.source === 'demo' ? 'The demo' : 'University account'}
              </td>
              <td className="py-2 text-right whitespace-nowrap">
                {/* See what they see (fix 57): not an administrator, who sees everything;
                    someone who hasn't signed in yet too (fix 60; 1.98.0: anyone the search
                    finds). A PI opens on their lab. An operator or administrator who leads
                    a lab is also seen as its PI (fix 67). */}
                {u.username !== me && u.role !== 'admin' && (
                  <button type="button"
                    onClick={() => startViewAs(u.username, (u.labs || []).length ? '/lab?tab=members' : '/home')
                      .catch((e) => setError(e.message))}
                    className="rounded border border-border px-2 py-0.5 text-xs hover:bg-accent"
                    aria-label={`View as ${u.username}`}>
                    View as
                  </button>
                )}
                {u.username !== me && u.role !== 'viewer' && (u.labs || []).length > 0 && (
                  <button type="button"
                    onClick={() => startViewAs(u.username, '/lab?tab=members', { asPi: true }).catch((e) => setError(e.message))}
                    className="ml-1 rounded border border-border px-2 py-0.5 text-xs hover:bg-accent"
                    title={`As the PI of ${u.labs.join(', ')}, read only`}
                    aria-label={`View as ${u.username}, as PI`}>
                    View as PI
                  </button>
                )}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )

  return (
    <div className="rounded-lg border border-border bg-card p-6 space-y-4">
      <div>
        <h3 className="text-sm font-medium mb-1 flex items-center gap-1.5">
          People and roles
          <InfoTip label="What the roles mean">
            <b>Viewer</b>: their own work. A viewer who leads a lab in nomad.toml is a PI and
            also sees that lab's people, workstations and storage; a lab's research assistant
            sees it as its PI does while one of its members (its PI says who, on the lab's
            Members page); one who teaches a course sees that course. <b>Operator</b>: everything, but changes nothing. <b>Admin</b>:
            everything, plus actions, data source and these roles. A change applies at once
            to what the server lets the person see; their menus catch up when they next load
            the page. It is kept in nomad.toml (<code>[console.roles]</code>), with a copy of
            the file as it was, so it stays; an account with a Console password keeps its
            role in the Console's own records.
          </InfoTip>
        </h3>
        <p className="text-xs text-muted-foreground">
          Everyone who has signed in, and anyone {file.path ? <code>{file.path}</code> : 'nomad.toml'} names
          who hasn't yet. Someone else appears after their first sign-in, as a viewer (unless the
          Console is set otherwise).
        </p>
      </div>
      {file.error && (
        <p className="text-xs text-amber-600 dark:text-amber-400" role="alert">
          {file.error}. {file.kept
            ? 'Meanwhile roles are as it last read'
            : 'Until it reads, everyone but accounts with a Console password is a viewer'}, and only
          accounts with a Console password can have their role changed here
          (<code>nomad config check</code> says what to fix).
        </p>
      )}
      {file.note && <p className="text-xs text-amber-600 dark:text-amber-400">{file.note}.</p>}
      {saved && <p className="text-xs text-emerald-700 dark:text-emerald-400" role="status">{saved}</p>}
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      {/* 1.98.0: anyone with an account on the clusters, found by their username */}
      <div className="space-y-1">
        <label className="block text-xs font-medium" htmlFor="people-search">Find anyone with an account on the clusters</label>
        <input id="people-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} maxLength={64}
               placeholder={`${cap(w.username)}, or part of one`}
               className="w-full max-w-sm rounded-md border border-border bg-background px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500" />
        <p className="text-[12px] text-muted-foreground">
          From the groups NØMAÐ reads on each cluster and the jobs: see what they see (View as), or give them a role
          before they sign in. Someone in no group but their own who has never run a job isn't found.
        </p>
      </div>
      {searching ? (
        found?.error ? <p className="text-xs text-destructive" role="alert">{found.error}</p>
          : !found ? <p className="text-xs text-muted-foreground">Looking…</p>
          : !found.people.length ? <p className="text-xs text-muted-foreground">No one on the clusters, or here, whose {w.username} holds “{found.q}”.</p>
          : (
            <>
              {table(found.people, true)}
              {found.more && <p className="text-[12px] text-muted-foreground">Only the first {found.people.length}: type more of the {w.username}.</p>}
            </>
          )
      ) : !people ? (
        !error && <p className="text-xs text-muted-foreground">Loading…</p>
      ) : table(people, false)}
      <Invites onChanged={load} />
    </div>
  )
}

export function SettingsPage() {
  const { theme, toggleTheme } = useTheme()
  const sections = [
    { id: 'account', label: 'Account', icon: UserCircle },
    { id: 'appearance', label: 'Appearance', icon: Palette },
    ...(isAdmin() ? [{ id: 'people', label: 'People', icon: Users },
                     { id: 'database', label: 'Database', icon: Database },
                     { id: 'offcampus', label: 'Off-campus page', icon: Globe },
                     { id: 'condos', label: 'Condo reports', icon: Boxes },
                     { id: 'advice', label: 'Advice shown', icon: Lightbulb }] : []),
    { id: 'about', label: 'About', icon: Monitor },
  ]
  // The versions really running (the sidebar's footer reads the same).
  const [versions, setVersions] = useState(null)
  useEffect(() => {
    fetch('/api/health').then((r) => (r.ok ? r.json() : null)).then(setVersions).catch(() => {})
  }, [])
  const [activeSection, setActiveSection] = useState('account')
  // What is left to set up for the condo reports, counted beside its name.
  const { data: condoStatus, refetch: recount } = useApi(isAdmin() ? '/condos/status' : null)
  const condoTodo = condoStatus?.todo || 0
  const wide = useWide()
  // On a phone the section opens under its name in the menu. Tapping it again
  // leaves it open: several hold forms, and closing would lose what was typed.
  const pick = (id, e) => {
    setActiveSection(id)
    if (!wide) reveal(e.currentTarget)
  }
  const [refreshInterval, setRefreshInterval] = useState(dashboardRefreshSeconds())
  const chooseInterval = (v) => {
    localStorage.setItem(REFRESH_KEY, String(v))
    setRefreshInterval(v)
  }

  const content = (
    <>
          {activeSection === 'account' && <Account />}

          {activeSection === 'appearance' && (
            <div className="rounded-lg border border-border bg-card p-6 space-y-6">
              <div>
                <h3 className="text-sm font-medium mb-1">Theme</h3>
                <p className="text-xs text-muted-foreground mb-3">Choose between dark and light mode</p>
                <div className="flex gap-3">
                  <button
                    onClick={() => theme !== 'dark' && toggleTheme()}
                    className={cn(
                      'flex items-center gap-2 rounded-lg border-2 px-4 py-3 text-sm transition-colors',
                      theme === 'dark' ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:border-muted-foreground'
                    )}
                  >
                    <Moon className="h-4 w-4" /> Dark
                  </button>
                  <button
                    onClick={() => theme !== 'light' && toggleTheme()}
                    className={cn(
                      'flex items-center gap-2 rounded-lg border-2 px-4 py-3 text-sm transition-colors',
                      theme === 'light' ? 'border-brand-500 bg-brand-500/10' : 'border-border hover:border-muted-foreground'
                    )}
                  >
                    <Sun className="h-4 w-4" /> Light
                  </button>
                </div>
              </div>

              <div>
                <h3 className="text-sm font-medium mb-1">Dashboard refresh interval</h3>
                <p className="text-xs text-muted-foreground mb-3">
                  How often the Dashboard checks for new data. Saved in this browser.
                </p>
                <div className="flex items-center gap-3">
                  {[2, 5, 10, 30, 60].map((v) => (
                    <button
                      key={v}
                      onClick={() => chooseInterval(v)}
                      className={cn(
                        'rounded-md border px-3 py-1.5 text-sm transition-colors',
                        refreshInterval === v ? 'border-brand-500 bg-brand-500/10 font-medium' : 'border-border hover:border-muted-foreground'
                      )}
                    >
                      {v}s
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {activeSection === 'people' && isAdmin() && <People />}

          {activeSection === 'database' && isAdmin() && <DataSource />}
          {activeSection === 'offcampus' && isAdmin() && <OffCampusPage />}
          {activeSection === 'condos' && isAdmin() && <CondoReportsPage onChanged={recount} />}
          {activeSection === 'advice' && isAdmin() && <AdviceShownPage />}

          {activeSection === 'about' && (
            <div className="rounded-lg border border-border bg-card p-6 space-y-4">
              <div className="space-y-2">
                <img src={wordmark} alt="NØMAÐ Console" width="768" height="303" decoding="async"
                     className="block w-full max-w-sm h-auto rounded-md" />
                <p className="nomad-type text-sm text-muted-foreground">
                  <b className="text-foreground">N</b><b className="text-foreground">Ø</b>de{' '}
                  <b className="text-foreground">M</b>onitoring <b className="text-foreground">A</b>nd{' '}
                  <b className="text-foreground">Ð</b>iagnostics
                </p>
                <p className="text-sm text-muted-foreground">For HPC clusters, lab workstations and storage.</p>
                <p className="text-sm text-muted-foreground">
                  {versions
                    ? `Console ${versions.console_version}${versions.nomad_version ? ` · nomad ${versions.nomad_version}` : ''}`
                    : '\u00a0'}
                </p>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                <a href="https://nomad-hpc.com" target="_blank" rel="noopener noreferrer"
                   className="text-brand-400 hover:underline">nomad-hpc.com</a>
                <a href="https://jtonini.github.io/nomad-hpc/" target="_blank" rel="noopener noreferrer"
                   className="text-brand-400 hover:underline">Documentation</a>
                <a href="https://github.com/jtonini/nomad-hpc" target="_blank" rel="noopener noreferrer"
                   className="text-brand-400 hover:underline">Source on GitHub</a>
                <a href="https://pypi.org/project/nomad-hpc/" target="_blank" rel="noopener noreferrer"
                   className="text-brand-400 hover:underline">nomad-hpc on PyPI</a>
              </div>
              <p className="text-sm text-muted-foreground">
                © 2026 João Tonini. Free software under the GNU Affero General Public License, version 3 or later (AGPL-3.0-or-later).
              </p>
              <div className="space-y-1.5 pt-3 border-t border-border">
                <p className="text-sm font-semibold">The paper</p>
                <p className="text-sm">
                  Tonini, J. F. R. (2026). NØMAÐ: Lightweight HPC Monitoring with Machine Learning-Based
                  Failure Prediction. <i>Journal of Open Research Software</i> 14: 17.{' '}
                  <a href="https://doi.org/10.5334/jors.686" target="_blank" rel="noopener noreferrer"
                     className="text-brand-400 hover:underline">doi:10.5334/jors.686</a>
                </p>
                <p className="text-xs text-muted-foreground">
                  The software:{' '}
                  <a href="https://doi.org/10.5281/zenodo.18614517" target="_blank" rel="noopener noreferrer"
                     className="text-brand-400 hover:underline">doi:10.5281/zenodo.18614517</a>
                </p>
              </div>
              <div className="text-xs text-muted-foreground space-y-1 pt-2 border-t border-border">
                <p>Built with React, Tailwind CSS, FastAPI and SQLite</p>
                <p>Powered by NØMAÐ</p>
              </div>
            </div>
          )}
    </>
  )

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Settings className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      </div>

      <div className="grid lg:grid-cols-4 gap-6">
        <div className="space-y-1">
          {sections.map((s) => {
            const Icon = s.icon
            return (
              <Fragment key={s.id}>
              <button
                onClick={(e) => pick(s.id, e)}
                aria-expanded={wide ? undefined : activeSection === s.id}
                className={cn(
                  'w-full flex items-center gap-3 rounded-md px-3 py-2.5 text-sm transition-colors scroll-mt-2',
                  activeSection === s.id
                    ? 'bg-brand-500/10 text-foreground font-medium'
                    : 'text-muted-foreground hover:text-foreground hover:bg-muted/50'
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {s.label}
                {s.id === 'condos' && condoTodo > 0 && (
                  <span className="ml-auto rounded-full bg-amber-500/15 px-1.5 text-xs font-medium text-amber-600 dark:text-amber-400"
                        title={`${condoTodo} to set up`} aria-label={`${condoTodo} to set up`}>{condoTodo}</span>
                )}
              </button>
              {!wide && activeSection === s.id && <div className="pt-1 pb-4 space-y-4">{content}</div>}
              </Fragment>
            )
          })}
        </div>

        {wide && <div className="lg:col-span-3 space-y-4">{content}</div>}
      </div>
      {/* A developer's view of the code: admins, and only where the repository
          is. Under the settings, not above the page's title. */}
      {isAdmin() && <ProjectHealthCard />}
    </div>
  )
}

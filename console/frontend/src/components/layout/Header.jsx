import { useState, useEffect, useRef } from 'react'
import { useWords } from '@/hooks/useWords'
import { cap } from '@/lib/words'
import { Link, useLocation } from 'react-router-dom'
import { Moon, Sun, ChevronDown, ChevronRight, Database, FlaskConical, LogOut, Menu, Settings, Bug, Eye, Undo2, UserRound } from 'lucide-react'
import { useTheme } from '@/hooks/useTheme'
import { cn } from '@/lib/utils'
import { backToOwnView, currentUser, inPiView, inRoleView, isAdmin, isStaff, rolesBelow, signOut, startPiView, startRoleView, startViewAs, stopViewAs, viewingAs } from '@/lib/session'
import { otherSources } from '@/lib/sites'
import { followPlace, useHere } from '@/hooks/useMenu'
import { trail } from '@/lib/nav'
import { SearchButton, SearchDialog, useSearchShortcut } from '@/components/layout/Search'

const API = '/api'

// Where you are, as the menu names it (fix 54): "Me › Home", "Admin ›
// People › Over time"; a name said once ("Cloud › Monitoring", not "Cloud ›
// Cloud › Monitoring"). Each part but the last opens its page (fix 117): The
// clusters its Overview, Nodes the Nodes page, and what you opened from there
// (a cluster, a node, a person, a job) a step of its own (lib/nav.js trail).
function Breadcrumb({ here, sections }) {
  const { pathname, search } = useLocation()
  const parts = trail(sections, here, pathname, search)
  if (!parts.length) return null
  return (
    <nav className="hidden min-w-0 items-center gap-1.5 text-sm text-muted-foreground lg:flex" aria-label="Breadcrumb">
      {parts.map((x, i) => {
        const last = i === parts.length - 1
        return (
          <span key={i} className={cn('flex min-w-0 items-center gap-1.5', last ? 'shrink' : 'shrink-[2]')}>
            {x.to ? (
              <Link to={x.to} onClick={() => x.item && followPlace(x.item, x.to)}
                className="max-w-[14rem] truncate rounded-sm underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500">
                {x.label}
              </Link>
            ) : (
              <span className={cn('max-w-[14rem] truncate', last && 'font-medium text-foreground')}
                aria-current={last ? 'page' : undefined}>{x.label}</span>
            )}
            {!last && <ChevronRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
          </span>
        )
      })}
    </nav>
  )
}

// The name in the header opens what is about you (fix 57): Settings, Report a
// problem, View as (an administrator), Sign out.
function UserMenu({ hats, ownLeads = [] }) {
  const u = currentUser()
  const [open, setOpen] = useState(false)
  const [asking, setAsking] = useState(false)
  const [piError, setPiError] = useState(null)
  const pi = inPiView(u)
  const rv = inRoleView(u)
  const ref = useRef(null)
  const button = useRef(null)
  const viewing = viewingAs(u)
  useEffect(() => {
    if (!open) return
    const away = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const esc = (e) => { if (e.key === 'Escape') { setOpen(false); button.current?.focus() } }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])
  if (!u) return null
  const item = 'flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-accent'
  return (
    <div className="relative" ref={ref}>
      <button ref={button} type="button" onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open}
        className="flex max-w-[11rem] items-center gap-1 rounded-md px-2 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground sm:max-w-none">
        <span className="truncate">{u.username} <span className="hidden sm:inline">({hats.length ? hats.join(', ') : u.role})</span></span>
        <ChevronDown className={cn('h-3 w-3 shrink-0 transition-transform', open && 'rotate-180')} aria-hidden="true" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-full z-[100] mt-1 w-56 rounded-lg border border-border bg-card py-1 shadow-lg">
          <Link role="menuitem" to="/settings" onClick={() => setOpen(false)} className={item}><Settings className="h-4 w-4" aria-hidden="true" />Settings</Link>
          <Link role="menuitem" to="/help" onClick={() => setOpen(false)} className={item}><Bug className="h-4 w-4" aria-hidden="true" />Ask for help</Link>
          {isAdmin(u) && !viewing && (
            <button role="menuitem" type="button" onClick={() => { setOpen(false); setAsking(true) }} className={item}>
              <Eye className="h-4 w-4" aria-hidden="true" />View as…
            </button>
          )}
          {/* Staff who lead a lab (fix 67): the view they would have as its PI, and back. */}
          {isStaff(u) && !viewing && ownLeads.length > 0 && (
            <button role="menuitem" type="button" className={item}
                    title={`The Console as the PI of ${ownLeads.join(', ')} sees it: My lab, its members and machines`}
                    onClick={() => startPiView().catch((e) => setPiError(e.message))}>
              <FlaskConical className="h-4 w-4" aria-hidden="true" />My PI view
            </button>
          )}
          {/* Staff (fix 119): the Console as a lower role sees it, as themselves. */}
          {isStaff(u) && !viewing && !pi && !rv && rolesBelow(u).map((r) => (
            <button key={r} role="menuitem" type="button" className={item}
                    title={ROLE_VIEW_TIPS[r]}
                    onClick={() => startRoleView(r).catch((e) => setPiError(e.message))}>
              <UserRound className="h-4 w-4" aria-hidden="true" />See it as {r === 'operator' ? 'an operator' : 'a viewer'}
            </button>
          ))}
          {piError && <p className="px-3 py-1 text-xs text-destructive">{piError}</p>}
          {(viewing || pi || rv) && (
            <button role="menuitem" type="button" onClick={stopViewAs} className={item}>
              <Undo2 className="h-4 w-4" aria-hidden="true" />{viewing ? 'Back to my view' : 'Back to my full view'}
            </button>
          )}
          <div className="my-1 border-t border-border" />
          <button role="menuitem" type="button" onClick={() => signOut()} className={item}><LogOut className="h-4 w-4" aria-hidden="true" />Sign out</button>
          {/* Every session of yours, here and on other computers (fix 77). */}
          {!viewing && (
            <button role="menuitem" type="button" onClick={() => signOut({ everywhere: true })} className={item}
                    title="Signs you out on every computer and browser where you are signed in to this Console">
              <LogOut className="h-4 w-4" aria-hidden="true" />Sign out everywhere
            </button>
          )}
        </div>
      )}
      {asking && <ViewAsDialog onClose={() => { setAsking(false); button.current?.focus() }} />}
    </div>
  )
}

// What each role's view is (fix 119), on its menu item.
const ROLE_VIEW_TIPS = {
  viewer: 'The Console as someone without a staff role sees it (a student or researcher): their menu, ' +
    'pages and what they may do, with your own account: your jobs, storage and sessions. Back to my full view returns.',
  operator: 'The Console as an operator sees it: every cluster, job and person, without Sites, Actions, the ' +
    'corridor display, View as or changing settings; with your own account. Back to my full view returns.',
}

// Whom to view as: anyone who has signed in to this Console, but an administrator.
export function ViewAsDialog({ onClose, initial = '' }) {
  const w = useWords()
  const [name, setName] = useState(initial)
  const [asPi, setAsPi] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const box = useRef(null)
  const form = useRef(null)
  const close = useRef(onClose)
  close.current = onClose
  // The focus stays in the dialog while it is open (Tab goes round its
  // controls), Escape closes it wherever the focus is, and the focus goes
  // back where it was.
  useEffect(() => {
    const opener = document.activeElement
    box.current?.focus()
    const keys = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); close.current(); return }
      if (e.key !== 'Tab' || !form.current) return
      const all = [...form.current.querySelectorAll('input, button:not([disabled])')]
      if (!all.length) return
      const first = all[0]
      const last = all[all.length - 1]
      if (!form.current.contains(document.activeElement)) { e.preventDefault(); first.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
    }
    document.addEventListener('keydown', keys)
    return () => {
      document.removeEventListener('keydown', keys)
      if (opener && document.contains(opener)) opener.focus?.()
    }
  }, [])
  const go = async (e) => {
    e.preventDefault()
    if (!name.trim()) return
    setBusy(true); setError(null)
    try {
      await startViewAs(name.trim(), asPi ? '/lab?tab=members' : '/home', { asPi })
    } catch (err) { setError(err.message); setBusy(false) }
  }
  return (
    <div className="fixed inset-0 z-[200] flex items-start justify-center bg-black/50 px-3 pt-24"
         onMouseDown={(e) => { if (e.target === e.currentTarget) { e.preventDefault(); onClose() } }}>
      <form ref={form} role="dialog" aria-modal="true" aria-label="View as" onSubmit={go}
        className="w-full max-w-sm space-y-3 rounded-xl border border-border bg-card p-5 shadow-2xl">
        <h2 className="text-base font-semibold">View as someone</h2>
        <p className="text-sm text-muted-foreground">
          See the Console as they see it: their Home, their jobs, their lab or course. Read only, for 30
          minutes (no longer than your own session), and noted in the audit log.
        </p>
        <input ref={box} value={name} onChange={(e) => setName(e.target.value)} maxLength={64}
          aria-label={`Their ${w.username}`} placeholder={cap(w.username)}
          className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500" />
        {/* fix 67: someone who leads a lab, as its PI, whatever role they also have */}
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <input type="checkbox" checked={asPi} onChange={(e) => setAsPi(e.target.checked)} />
          As the PI of the labs they lead (an administrator too)
        </label>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-accent">Cancel</button>
          <button type="submit" disabled={busy || !name.trim()} className="rounded-md bg-brand-500 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-600 disabled:opacity-60">View as</button>
        </div>
      </form>
    </div>
  )
}

// While an administrator views as someone: whom, until when, and the way back.
// At its time the session ends here too (back to the administrator's own),
// rather than at the next request.
export function ViewAsBanner() {
  const v = viewingAs()
  const pi = inPiView()
  const rv = inRoleView()
  const ends = (v || pi || rv)?.view_as_until || 0
  useEffect(() => {
    if (!ends) return
    const t = setTimeout(() => backToOwnView(), Math.max(0, ends - Date.now()))
    return () => clearTimeout(t)
  }, [ends])
  if (!v && !pi && !rv) return null
  // A PI view lasts as long as the session (fix 67): the day too when it isn't today.
  const endsAt = ends ? new Date(ends) : null
  const until = endsAt
    ? (endsAt.toDateString() === new Date().toDateString()
      ? endsAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
      : endsAt.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' }))
    : null
  return (
    <div role="status" className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 border-b border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-sm">
      <Eye className="h-4 w-4 shrink-0 text-amber-500" aria-hidden="true" />
      {v ? (
        <span>
          Viewing as <b>{v.username}</b>{v.as_pi ? ", as their lab's PI" : ''}: what they see, read only{until ? `, until ${until}` : ''}.
        </span>
      ) : rv ? (
        // Their own session as a lower role (fix 119): what that role may do, they may do here.
        <span>
          Seeing the Console as {rv.role_view === 'operator' ? 'an' : 'a'} <b>{rv.role_view}</b> sees it, with your own
          account{until ? `, until ${until}` : ''}.
        </span>
      ) : (
        // Their own session as a viewer (fix 67): what a PI may do, they may do here.
        <span>Your <b>PI view</b>: the Console as your lab's PI sees it{until ? `, until ${until}` : ''}.</span>
      )}
      <button type="button" onClick={stopViewAs} className="rounded-md border border-amber-500/60 px-2 py-0.5 text-xs font-medium hover:bg-amber-500/20">
        {v ? 'Back to my view' : 'Back to my full view'}
      </button>
    </div>
  )
}

export function Header({ onMenu }) {
  const { theme, toggleTheme } = useTheme()
  const [clusters, setClusters] = useState([])
  const [active, setActive] = useState(null)
  const [open, setOpen] = useState(false)
  const [switching, setSwitching] = useState(false)
  const dropdownRef = useRef(null)
  const { sections, facts, here } = useHere()
  const [searching, setSearching] = useState(false)
  useSearchShortcut(setSearching)

  const fetchClusters = async () => {
    try {
      const [availRes, activeRes] = await Promise.all([
        fetch(`${API}/clusters/available`),
        fetch(`${API}/clusters/active`),
      ])
      const avail = await availRes.json()
      const act = await activeRes.json()
      setClusters(avail.clusters || [])
      setActive(act)
    } catch (e) {
      // Ignore - backend may not be ready
    }
  }

  // What a viewer is, in words: "PI" when they lead a lab, "research
  // assistant" when they assist one (fix 59), "instructor" when they teach a
  // course. None is a role of its own (all are viewers), so the header says
  // which, from the same answers the menu uses.
  const viewer = currentUser()?.role === 'viewer'
  const hats = viewer ? [
    (facts.led || facts.labs).length ? 'PI' : null,
    (facts.assists || []).length ? 'research assistant' : null,
    facts.teaches ? 'instructor' : null,
  ].filter(Boolean) : []

  // Switching the data source changes it for everyone, so only admins get
  // the picker; nobody else needs the list. And only when there is another
  // database to switch to, one added on the old Clusters page (fix 94): the
  // hub's sync replaced them, and a picker with only "Local" in it said
  // nothing.
  const canSwitch = isAdmin()
  useEffect(() => { if (canSwitch) fetchClusters() }, [canSwitch])
  const showPicker = canSwitch && otherSources(clusters, active)

  useEffect(() => {
    const handleClick = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  const switchCluster = async (id) => {
    setSwitching(true)
    try {
      const res = await fetch(`${API}/clusters/active/${id}`, { method: 'POST' })
      const result = await res.json()
      if (result.status === 'switched') {
        setActive(result)
        setOpen(false)
        window.location.reload() // Refresh all data
      } else {
        alert(result.detail || 'Failed to switch cluster')
      }
    } catch (e) {
      alert('Failed to switch: ' + e.message)
    } finally {
      setSwitching(false)
    }
  }

  return (
    <header className="flex h-14 items-center justify-between gap-2 border-b border-border bg-background px-3 sm:px-6">
      <div className="flex min-w-0 items-center gap-1">
      {/* The menu, on a phone (beside the page from md up) */}
      {onMenu && (
        <button onClick={onMenu} aria-label="Open menu"
          className="-ml-1 rounded-md p-2.5 text-muted-foreground hover:bg-accent hover:text-accent-foreground md:hidden">
          <Menu className="h-5 w-5" />
        </button>
      )}
      {/* Cluster selector */}
      {showPicker ? (
      <div className="relative" ref={dropdownRef}>
        <button
          onClick={() => setOpen(!open)}
          className={cn(
            'flex items-center gap-2 rounded-md px-3 py-1.5 text-sm transition-colors',
            'border border-border hover:border-brand-500/50 hover:bg-accent/50'
          )}
        >
          <Database className="h-3.5 w-3.5 text-brand-500" />
          <span className="font-medium">{active?.name || 'Local'}</span>
          <ChevronDown className={cn('h-3 w-3 text-muted-foreground transition-transform', open && 'rotate-180')} />
        </button>

        {open && (
          <div className="absolute top-full left-0 mt-1 w-64 rounded-lg border border-border bg-card shadow-lg z-[100] backdrop-blur-sm">
            <div className="px-3 py-2 border-b border-border">
              <span className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                Switch Cluster
              </span>
            </div>
            <div className="py-1 max-h-64 overflow-y-auto">
              {clusters.map((c) => (
                <button
                  key={c.id}
                  onClick={() => switchCluster(c.id)}
                  disabled={switching || c.is_active || (!c.synced && c.id !== 'local')}
                  className={cn(
                    'w-full text-left px-3 py-2 text-sm transition-colors',
                    c.is_active ? 'bg-brand-500/10 text-brand-400' :
                    !c.synced && c.id !== 'local' ? 'text-muted-foreground/50 cursor-not-allowed' :
                    'hover:bg-muted/50'
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium">{c.name}</span>
                    <div className="flex items-center gap-1.5">
                      {c.is_active && <span className="text-[10px] text-brand-400">Active</span>}
                      {!c.synced && c.id !== 'local' && (
                        <span className="text-[10px] text-amber-400">Not synced</span>
                      )}
                    </div>
                  </div>
                  {c.hostname && (
                    <div className="text-[10px] text-muted-foreground">{c.hostname}</div>
                  )}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
      ) : null}
      <Breadcrumb here={here} sections={sections} />
      </div>

      {/* Right side */}
      <div className="flex shrink-0 items-center gap-1 sm:gap-3">
        <SearchButton onOpen={() => setSearching(true)} />
        <SearchDialog open={searching} onClose={() => setSearching(false)} sections={sections} />
        <button
          onClick={toggleTheme}
          className="rounded-md p-2.5 text-muted-foreground hover:bg-accent hover:text-accent-foreground transition-colors"
          aria-label="Toggle theme"
        >
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
        <UserMenu hats={hats} ownLeads={facts.ownLeads || []} />
      </div>
    </header>
  )
}

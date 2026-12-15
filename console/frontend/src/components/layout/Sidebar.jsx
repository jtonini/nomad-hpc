import { Link, useLocation } from 'react-router-dom'
import { useState, useEffect } from 'react'
import { cn } from '@/lib/utils'
import { followPlace, useHere } from '@/hooks/useMenu'
import { useApi } from '@/hooks/useApi'
import { signLabel, signOf } from '@/lib/signs'
// Small, hashed copy (/assets/...): the PNG was 1.3 MB for a 256-px band.
import wordmark from '@/assets/nomad-wordmark.webp'

// The menu by audience (fix 54; lib/nav.js holds what is in it): Me, My
// lab, My courses, The clusters, Admin, Help. It reflects what a person can
// actually use. This is presentation only -- the API enforces access on
// every request, because anyone can type a URL. Without it a viewer would
// see a sidebar of pages that answer 403.

// Each section's tone (lib/nav.js): its icons' colour, the mark beside the
// page you are on, and a dot by its name. Written out whole, so Tailwind
// keeps every class. The words stay the theme's: the colour only helps.
// Not amber or red: those mean "worth a look" and "wrong" on every page.
const TONES = {
  me: { icon: 'text-indigo-600 dark:text-indigo-400', mark: 'bg-indigo-500', dot: 'bg-indigo-500' },
  lab: { icon: 'text-emerald-600 dark:text-emerald-400', mark: 'bg-emerald-500', dot: 'bg-emerald-500' },
  courses: { icon: 'text-pink-600 dark:text-pink-400', mark: 'bg-pink-500', dot: 'bg-pink-500' },
  clusters: { icon: 'text-sky-600 dark:text-sky-400', mark: 'bg-sky-500', dot: 'bg-sky-500' },
  admin: { icon: 'text-fuchsia-600 dark:text-fuchsia-400', mark: 'bg-fuchsia-500', dot: 'bg-fuchsia-500' },
  cloud: { icon: 'text-teal-600 dark:text-teal-400', mark: 'bg-teal-500', dot: 'bg-teal-500' },
  help: { icon: 'text-muted-foreground', mark: 'bg-muted-foreground', dot: 'bg-muted-foreground' },
}
const toneOf = (t) => TONES[t] || TONES.help

// A sign beside an item (nomad 1.82.0): amber when something waits for you,
// grey when it is only news. Only the caller's own counts.
function Sign({ sign }) {
  if (!sign) return null
  return (
    <span aria-hidden="true"
          className={cn('ml-auto shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[12px] leading-4',
            sign.you ? 'bg-amber-500/15 font-medium text-amber-700 dark:text-amber-300' : 'bg-muted text-muted-foreground')}>
      {sign.text}
    </span>
  )
}

function Item({ item, here, depth = 0, tone, signs }) {
  const Icon = item.icon
  const t = toneOf(tone)
  const sign = signOf(item.sign, signs)
  const active = Boolean(here) && (here.item ? here.item === item : here.to === item.to && here.label === item.label)
  return (
    <Link
      to={item.to}
      onClick={() => followPlace(item.label, item.to)}
      aria-current={active ? 'page' : undefined}
      aria-label={sign ? `${item.label}${signLabel(sign)}` : undefined}
      className={cn(
        'relative flex items-center gap-3 rounded-md px-3 py-2 transition-colors',
        'hover:bg-sidebar-accent hover:text-sidebar-accent-foreground',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500',
        active
          ? 'bg-sidebar-accent text-sidebar-accent-foreground font-medium'
          : 'text-sidebar-foreground',
        depth > 0 ? 'ml-7 py-1.5 text-[13px]' : 'text-sm',
      )}
    >
      {active && <span className={cn('absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-full', t.mark)} aria-hidden="true" />}
      {Icon && depth === 0 && <Icon className={cn('h-[18px] w-[18px] shrink-0', t.icon)} aria-hidden="true" />}
      {!Icon && depth === 0 && <span className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />}
      <span className="min-w-0">{item.label}</span>
      <Sign sign={sign} />
    </Link>
  )
}

function Group({ item, here, tone, signs }) {
  const Icon = item.icon
  return (
    <div>
      <div className="flex items-center gap-3 px-3 py-2 text-sm text-sidebar-foreground">
        {Icon && <Icon className={cn('h-[18px] w-[18px] shrink-0', toneOf(tone).icon)} aria-hidden="true" />}
        <span>{item.label}</span>
      </div>
      {item.children.map((c) => <Item key={c.to} item={c} here={here} depth={1} tone={tone} signs={signs} />)}
    </div>
  )
}

export function Sidebar({ open = false, onClose = () => {} }) {
  const { sections, here } = useHere()
  // The menu's signs: asked again every minute, and on each new page (the
  // server keeps each person's for half a minute, so this costs little).
  const { pathname } = useLocation()
  const { data: signed, refetch } = useApi('/home/signs', { refreshInterval: 60000 })
  const signs = signed?.signs || null
  useEffect(() => { refetch() }, [pathname, refetch])

  const [nomadVersion, setNomadVersion] = useState(null)
  useEffect(() => {
    fetch('/api/health')
      .then(r => r.json())
      .then(d => setNomadVersion(d.nomad_version))
      .catch(() => setNomadVersion(null))
  }, [])

  // On a phone the menu is a panel over the page (App opens it from the
  // header and closes it on every page change); Escape closes it too.
  useEffect(() => {
    if (!open) return
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  return (
    <>
    {open && (
      <div className="fixed inset-0 z-40 bg-black/50 md:hidden" onClick={onClose} aria-hidden="true" />
    )}
    <aside
      className={cn(
        'fixed inset-y-0 left-0 z-50 flex h-full w-72 max-w-[85vw] flex-col border-r border-sidebar-border bg-sidebar',
        'transition-transform duration-200 md:static md:z-auto md:w-64 md:max-w-none md:translate-x-0',
        open ? 'translate-x-0 shadow-xl' : '-translate-x-full',
      )}
      aria-label="Menu"
    >
      {/* Logo — cropped hero wordmark band, full-bleed for presence, with
          what the name stands for under the wordmark, as on the sign-in page.
          The band is dark in either theme; at the desktop sidebar's 256 px
          the line fits as it is, and narrower it shrinks (index.css,
          .nomad-band; fix 52). */}
      <div className="nomad-band relative border-b border-sidebar-border">
        <img
          src={wordmark}
          alt="NØMAÐ Console"
          width="768"
          height="303"
          decoding="async"
          fetchpriority="high"
          className="w-full h-auto block"
        />
        <div className="nomad-type nomad-tagline">
          <span aria-hidden="true">
            <b>N</b><b>Ø</b>de <b>M</b>onitoring <b>A</b>nd <b>Ð</b>iagnostics
          </span>
          <span className="sr-only">Node Monitoring And Diagnostics</span>
        </div>
      </div>

      {/* Navigation, one block per audience */}
      <nav className="flex-1 overflow-y-auto px-3 py-3" aria-label="Main">
        {sections.filter((s) => s.items.some((item) => !item.hidden)).map((s) => (
          <div key={s.title} className="pb-2">
            <h2 className="flex items-center gap-2 px-3 pt-3 pb-1 text-[12px] font-semibold uppercase tracking-widest text-muted-foreground">
              <span className={cn('h-1.5 w-1.5 rounded-full', toneOf(s.tone).dot)} aria-hidden="true" />
              {s.title}
            </h2>
            <div className="space-y-0.5">
              {s.items.filter((item) => !item.hidden).map((item) => (item.children
                ? <Group key={item.label} item={item} here={here} tone={s.tone} signs={signs} />
                : <Item key={item.label} item={item} here={here} tone={s.tone} signs={signs} />))}
            </div>
          </div>
        ))}
      </nav>

      {/* Footer */}
      <div className="border-t border-sidebar-border px-5 py-3">
        <p className="text-[12px] text-muted-foreground">
          Console 0.1.0{nomadVersion ? ` · nomad ${nomadVersion}` : ''}
        </p>
      </div>
    </aside>
    </>
  )
}

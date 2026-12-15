// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
// The menu (fix 54), grouped by who is asking and what they want rather than
// by what each part of nomad is called: Me, My lab, My courses, The
// clusters, Admin, Help. Presentation only: the API decides what each person
// may see on every request, because anyone can type an address.
//
// The Sidebar draws it, the Header names where you are from it, and Search
// offers its places. Each item's `to` may carry parameters (/lab?tab=storage):
// the item is where you are when the address has the same path and every one
// of those parameters; of several such items the one naming the most wins.

import {
  Home, ListChecks, Gauge, HardDrive, Users, FlaskConical, School, LayoutDashboard,
  Building2, Cpu, MonitorPlay, Network, Bell, Route, Lightbulb, FileBarChart,
  UsersRound, BrainCircuit, ClipboardCheck, SquareTerminal, Activity, Cloud,
  BookOpen, Bug, Library, Settings, Monitor, ShieldAlert, Send, PieChart, Tv, FileText, ScrollText, LifeBuoy,
  FolderOpen, KeyRound, Terminal, IdCard,
} from 'lucide-react'

const STAFF = ['admin', 'operator']

// ctx: { role, me, hasLab, hasCourse, hasCloud }
//
// Each section has a tone (nomad 1.82.0): the colour of its icons in the
// menu, so whose a page is reads at a glance: yours, your lab's, your
// course's, the clusters', staff's. An item's `sign` names the count beside
// it (lib/signs.js, /api/home/signs): only when something waits or goes on.
//
// Fewer entries (fix 57): one per kind of page. Pages of one kind are a
// family -- an item's `pages` -- shown as tabs across the top of each of
// them (PageFamily), so the menu names the kind once: How I'm doing, its
// Over time and What would help; Overview and Systems and busy times; Labs,
// and Groups (Group reports are in Groups since fix 66). Settings and Report a problem are under the
// name in the header; still found by search (hidden items).
export function menuFor(ctx) {
  const role = ctx.role || 'viewer'
  const staff = STAFF.includes(role)
  const admin = role === 'admin'
  const me = ctx.me || ''
  const mine = me ? `?user_name=${encodeURIComponent(me)}` : ''
  const self = me ? `?user=${encodeURIComponent(me)}` : ''

  // One page since fix 121: Over time and What would help, which were its
  // tabs, are on it; their addresses, which send you there, are its own.
  const doing = { label: "How I'm doing", to: '/me', icon: Gauge,
    also: [`/edu/trajectory${self}`, `/edu/recommendations${self}`] }
  const sections = [
    {
      title: 'Me', tone: 'me',
      items: [
        { label: 'Home', to: '/home', icon: Home, sign: 'jobs' },
        // The jobs of yours that ended, each explained; running and waiting
        // ones are on Home, and open here too.
        { label: 'My jobs', to: `/edu/explain${mine}`, icon: ListChecks },
        // A job script of yours, sized and sent as you; Run it again (fix 75).
        // Staff's, and everyone's where nomad.toml opens it (fix 122).
        { label: 'Submit a job', to: '/submit', icon: Send, hidden: !staff && !ctx.submit },
        // Your files on a cluster, put there and taken back from the browser (fix 135): where a
        // cluster's gate lets files be moved, and [console.files] opens it to you.
        { label: 'My files', to: '/files', icon: FolderOpen, hidden: !ctx.files,
          words: 'files upload download transfer copy move put drag drop rsync scp folder' },
        // Staff: found on Home's cards and in search, not in the menu.
        { ...doing, hidden: staff },
        { label: 'My storage', to: '/storage', icon: HardDrive, hidden: staff, sign: 'storage' },
        // Your account on each cluster, and asking for one (nomad 1.76.0): where people
        // ask for their own ([console.labs.accounts] people_ask), or a PI asked for one.
        { label: 'My accounts', to: '/accounts', icon: IdCard, hidden: staff || !ctx.accounts, sign: 'accounts',
          words: 'account accounts request new access join lab sponsor' },
      ],
    },
  ]

  // A PI: the labs they lead. Staff have every lab under Admin.
  if (ctx.hasLab && !staff) {
    sections.push({
      title: 'My lab', tone: 'lab',
      items: [
        // A member's page, whole (fix 121): Over time and What would help in one.
        { label: 'Members', to: '/lab?tab=members', icon: Users, sign: 'approve', also: ['/edu/recommendations'], pages: [
          { label: 'Members', to: '/lab?tab=members' },
          { label: "How they're doing", to: '/edu/trajectory' },
        ] },
        { label: "The lab's jobs", to: '/edu/explain', icon: ListChecks },
        // Its share of each cluster, and who waited (fix 83).
        { label: 'Cluster use', to: '/lab?tab=clusters', icon: PieChart, words: 'share condo' },
        // Only for a lab that has some (fix 123): no page that can only say "none".
        { label: 'Workstations', to: '/lab?tab=workstations', icon: Monitor, hidden: ctx.labWorkstations === 0 },
        { label: 'Storage', to: '/lab?tab=storage', icon: HardDrive, hidden: ctx.labStorage === 0 },
        // The report emailed to a PI each term (fix 126): the PI's, not a research assistant's.
        { label: 'Term report', to: '/lab/report', icon: FileText, hidden: !ctx.leadsLab },
      ],
    })
  }

  // Someone who teaches a course this term (staff: under Admin).
  if (ctx.hasCourse && !staff) {
    sections.push({
      title: 'My courses', tone: 'courses',
      items: [{ label: 'My courses', to: '/courses', icon: School }],
    })
  }

  // Overview, with Systems and busy times for staff; for everyone else one page
  // with how long jobs wait and when it's busiest (fix 122), its address theirs.
  const clusters = [
    { label: 'Overview', to: '/dashboard', icon: LayoutDashboard, ...(staff
      ? { pages: [{ label: 'Overview', to: '/dashboard' }, { label: 'Systems and busy times', to: '/infrastructure' }] }
      : { also: ['/infrastructure'] }) },
    { label: 'Nodes', to: '/nodes', icon: Cpu },
  ]
  if (staff) {
    clusters.push(
      { label: 'Interactive servers', to: '/interactive', icon: MonitorPlay },
      { label: 'Job similarity', to: '/network', icon: Network },
    )
  }
  sections.push({ title: 'The clusters', tone: 'clusters', items: clusters })

  if (staff) {
    const work = [
      // What needs attention now, and how each site has been doing (fix 128: one entry;
      // Alerts and Trends and signals were two, about the same things).
      { label: 'Alerts and trends', to: '/alerts', icon: Bell, sign: 'alerts', pages: [
        { label: 'Now', to: '/alerts', words: 'alerts' },
        { label: 'Trends', to: '/insights', words: 'signals insights' },
        { label: 'Dynamics', to: '/dynamics' },
      ] },
      { label: 'Policy watch', to: '/watch', icon: ShieldAlert, sign: 'watch' },
      { label: 'Jobs', to: '/edu/explain', icon: ListChecks },
      { label: 'People', to: '/edu/trajectory', icon: Route, pages: [
        { label: 'Over time', to: '/edu/trajectory' },
        { label: 'Recommendations', to: '/edu/recommendations' },
      ] },
      { label: 'Labs and groups', to: '/diagnostics?tab=labs', icon: FlaskConical, pages: [
        { label: 'Labs', to: '/diagnostics?tab=labs' },
        // Group reports open under each group's row (fix 66): found by that name too.
        { label: 'Groups', to: '/groups', words: 'group reports' },
        // Each lab's report to its PI each term, and the summary (fix 126).
        { label: 'Term reports', to: '/lab/report', words: 'lab report term summary' },
      ] },
    ]
    if (ctx.hasCourse) work.push({ label: 'Courses', to: '/courses', icon: School })
    work.push(
      { label: 'Queue waits', to: '/predict', icon: BrainCircuit },
      // Sites (admins): that each site's data comes in, the hub's syncs (fix 94; was under The clusters).
      { label: 'Checks', to: '/readiness', icon: ClipboardCheck, pages: [
        { label: 'Data readiness', to: '/readiness' },
        { label: 'Diagnostics', to: '/diagnostics' },
        ...(admin ? [{ label: 'Sites', to: '/sites', words: 'sync syncs hub maintenance' }] : []),
      ] },
    )
    // When each license of the center's software ends (fix 137, nomad 1.56.0).
    work.push({ label: 'Licenses', to: '/licenses', icon: KeyRound, sign: 'licenses',
      words: 'license licence renew renewal expire expiry expiration certificate posit rstudio flexlm gurobi ansys' })
    if (admin) work.push({ label: 'Actions', to: '/actions', icon: SquareTerminal })
    // The hallway screen's preview and setup (fix 99).
    if (admin) work.push({ label: 'Corridor display', to: '/corridor', icon: Tv, words: 'screen hallway tv kiosk' })
    // A terminal on a machine as its admin account (nomad 1.69.0), where [console.shell] turns it on.
    if (admin && ctx.shell) work.push({ label: 'Shell', to: '/shell', icon: Terminal,
      words: 'terminal ssh command line login root sudo' })
    work.push({ label: 'Audit log', to: '/activity', icon: Activity })
    sections.push({ title: 'Admin', tone: 'admin', items: work })

    if (ctx.hasCloud) {
      sections.push({
        title: 'Cloud', tone: 'cloud',
        items: [
          { label: 'Cloud', to: '/cloud', icon: Cloud, pages: [
            { label: 'Monitoring', to: '/cloud' },
            { label: 'Analytics', to: '/cloud/analytics' },
            { label: 'Forecast', to: '/cloud/forecast' },
          ] },
        ],
      })
    }
  }

  sections.push({
    title: 'Help', tone: 'help',
    items: [
      // How to read the Console and size a job, for everyone (fix 121); nomad's
      // reference (collectors, commands, settings), which Guide opened before, for staff.
      { label: 'Guide', to: '/guide', icon: BookOpen },
      // A request to the computing center (fix 134), by the name the site gives it
      // ([support] team: "Ask HPC"; "Ask Research Computing" by default).
      { label: `Ask ${ctx.team || 'Research Computing'}`, to: '/help', icon: LifeBuoy, sign: 'help',
        words: 'help support question problem contact request ticket' },
      { label: 'Reference', to: '/reference', icon: Library, hidden: !staff },
      // Research computing's policies (fix 129: [[console.policies]] in
      // nomad.toml): for everyone once there is one; staff always, to add them.
      { label: 'Policies', to: '/policies', icon: ScrollText, hidden: !staff && !ctx.policies,
        words: 'policy rules usage terms acceptable use' },
      // Under the name in the header; here for search and for "where am I".
      { label: 'Report a problem', to: '/issue', icon: Bug, hidden: true },
      { label: 'Settings', to: '/settings', icon: Settings, hidden: true },
    ],
  })
  return sections
}

// Every place in the menu, flat, for search: each item, and each page of a
// family under its item's name: { label, to, also, section, parent, item }.
export function places(sections) {
  const out = []
  for (const s of sections) {
    for (const item of s.items) {
      out.push({ ...item, section: s.title, parent: null, item })
      for (const pg of item.pages || []) {
        if (pg.to !== item.to) out.push({ ...pg, section: s.title, parent: item.label, item })
      }
    }
  }
  return out
}

function split(to) {
  const i = to.indexOf('?')
  return i < 0 ? [to, new URLSearchParams()] : [to.slice(0, i), new URLSearchParams(to.slice(i + 1))]
}

// How well `to` names where you are: -1 when it doesn't, else the number of
// its parameters (all of which the address has, with the same values).
export function matchScore(to, pathname, search) {
  const [path, want] = split(to)
  if (path !== pathname) return -1
  const have = new URLSearchParams(search || '')
  let n = 0
  for (const [k, v] of want) {
    if (have.get(k) !== v) return -1
    n += 1
  }
  return n
}

// The place you are at: the menu item whose page (or one of its family's,
// or an address it also stands for) best matches the address, else the first
// item with the same path; `page` names the family's page when it isn't the
// item's own name. null when the menu has no such page (one reached by a
// link). `stay` (an item's label) keeps that item when one of its pages
// matches at all: an address can be in two families (Over time is a PI's
// Members page, and with ?user=them their own How I'm doing page too), and
// the family you came by is the one you are in (placeTracker says which).
export function whereAmI(sections, pathname, search, stay = null) {
  const all = places(sections)
  let best = null
  let bestScore = -1
  let samePath = null
  let kept = null
  let keptScore = -1
  for (const p of all) {
    for (const to of [p.to, ...(p.also || [])]) {
      const sc = matchScore(to, pathname, search)
      if (sc > bestScore) { best = p; bestScore = sc }
      if (stay && p.item.label === stay && sc > keptScore) { kept = p; keptScore = sc }
      if (!samePath && split(to)[0] === pathname) samePath = p
    }
  }
  const found = kept || best || samePath
  if (!found) {
    // A page the menu doesn't list (fix 117): under the one it is reached from.
    const up = UNDER[pathname]
    const parent = up ? whereAmI(sections, up.parent, '', stay) : null
    return parent ? { ...parent, under: up.label } : null
  }
  const top = all.find((p) => p.item === found.item && p.parent === null)
  let page = found.parent ? found.label : null
  let pageTo = found.parent ? found.to : null
  // A family's first page is the item's own address under another name
  // (People: Over time): named too.
  if (!page) {
    const own = (top.item.pages || []).find((pg) => pg.to === top.item.to)
    if (own && own.label !== top.label) { page = own.label; pageTo = own.to }
  }
  return { ...top, page, pageTo }
}

// Pages the menu doesn't list, each under the page it is reached from (fix
// 117), so the menu and the trail say where you are: a node's timeline under
// Nodes, Cluster management under Sites, a group's report under Groups.
// steps: what the address opens on the way, as links to the parent page.
const UNDER = {
  '/nodes/timeline': {
    parent: '/nodes',
    label: 'Timeline',
    steps: (p) => {
      const site = p.get('site')
      const node = p.get('node')
      if (!site) return []
      const out = [{ label: site, to: `/nodes?${new URLSearchParams({ cluster: site })}` }]
      if (node) out.push({ label: node, to: `/nodes?${new URLSearchParams({ cluster: site, node })}` })
      return out
    },
  },
  '/clusters': { parent: '/sites', label: 'Cluster management' },
  '/edu/reports': { parent: '/groups', label: 'Group reports' },
}

// What an address opens beyond its menu page (fix 117): a cluster, a node, a
// person, a job, a server, a lab. Per path, the parameters that open
// something, in the order they nest, each with the ones that only go with it
// (a job's site); a parameter the menu's own address already names (My jobs'
// ?user_name=you, a lab tab's ?tab=) is that page, not a step. Others (a sort,
// a filter of states, a number of days) are how the page is shown, kept on
// the way back.
const TAB_STEPS = {
  workstations: [['site'], ['host']],
  storage: [['server'], ['path'], ['fs', 'site']],
  nodes: [['node', 'cluster']],
  labs: [['lab']],
}
const DIAG_TABS = { network: 'Network', storage: 'Storage', workstations: 'Workstations', nodes: 'Nodes' }
const STEPS = {
  '/nodes': () => [['cluster'], ['node']],
  '/edu/explain': () => [['user_name'], ['cluster'], ['job', 'site', 'submit']],
  '/edu/trajectory': () => [['user']],
  '/edu/recommendations': () => [['user']],
  '/courses': () => [['course']],
  '/lab': (p) => TAB_STEPS[p.get('tab')] || [],
  '/diagnostics': (p) => [['tab'], ...(TAB_STEPS[p.get('tab')] || [])],
}
const NAMED = {
  job: (v) => `Job ${v}`,
  tab: (v) => DIAG_TABS[v] || null,
}

// Each step, linked to the address with the steps after it taken off.
export function stepsOf(pathname, search, consumed = []) {
  const params = new URLSearchParams(search || '')
  const steps = ((STEPS[pathname] && STEPS[pathname](params)) || [])
    .filter(([key]) => params.get(key) && !consumed.includes(key))
    .map(([key, ...also]) => ({ keys: [key, ...also], label: (NAMED[key] || String)(params.get(key)) }))
    .filter((s) => s.label)
  return steps.map((s, i) => {
    const keep = new Set(steps.slice(0, i + 1).flatMap((x) => x.keys))
    const next = new URLSearchParams(params)
    for (const later of steps.slice(i + 1)) for (const k of later.keys) if (!keep.has(k)) next.delete(k)
    const q = next.toString()
    return { label: s.label, to: pathname + (q ? `?${q}` : '') }
  })
}

function sameAddress(to, pathname, search) {
  if (!to) return false
  const [path, want] = split(to)
  const have = new URLSearchParams(search || '')
  if (path !== pathname || [...want.keys()].length !== [...have.keys()].length) return false
  return [...want].every(([k, v]) => have.get(k) === v)
}

// The trail in the header (fix 54; links, fix 117): section › item › page ›
// what the address opens, each a link back except where you are. A section
// opens its first page (The clusters: Overview; Me: Home); a name said once
// (Cloud › Monitoring, not Cloud › Cloud › Monitoring). Each part: { label,
// to (null: not a link), item (the menu item to stay in, for placeTracker) }.
export function trail(sections, here, pathname, search) {
  if (!here) return []
  const sec = sections.find((s) => s.title === here.section)
  const first = sec ? sec.items.find((i) => !i.hidden) : null
  const parts = [
    { label: here.section, to: first ? first.to : null, item: first ? first.label : null },
    { label: here.label, to: here.item.to, item: here.label },
  ]
  if (here.page) parts.push({ label: here.page, to: here.pageTo, item: here.label })
  if (here.under) {
    const up = UNDER[pathname]
    for (const s of (up && up.steps ? up.steps(new URLSearchParams(search || '')) : [])) {
      parts.push({ ...s, item: here.label })
    }
    parts.push({ label: here.under, to: null, item: here.label })
  } else {
    // The menu's own address for this page: the family page's, else the
    // item's or one it also stands for (fix 121), whichever names it best.
    const own = (here.page ? [here.pageTo] : [here.item.to, ...(here.item.also || [])])
      .map((to) => [to, matchScore(to, pathname, search)])
      .sort((x, y) => y[1] - x[1])[0]
    const consumed = own && own[1] >= 0 ? [...split(own[0])[1].keys()] : []
    for (const s of stepsOf(pathname, search, consumed)) parts.push({ ...s, item: here.label })
  }
  const said = parts.filter((x, i) => x.label && x.label !== parts[i - 1]?.label)
  return said.map((x, i) => ({
    ...x,
    to: i === said.length - 1 || sameAddress(x.to, pathname, search) ? null : x.to,
  }))
}

// Which family you are in, from one address to the next (fix 57): the one
// whose link you followed (the menu, a family's tabs, search), and after
// that the same one while the page only changes whom or what it shows --
// the same path and ?tab -- as Over time does when it opens your own record.
// Any other move is placed afresh. One per page load, shared by the
// Sidebar, the Header and the tabs, so they agree.
export function placeTracker() {
  let last = null       // { label, path, tab }
  let followed = null   // { label, to, at }
  return {
    followed(label, to, now = Date.now()) { followed = { label, to, at: now } },
    here(sections, pathname, search, now = Date.now()) {
      const tab = new URLSearchParams(search || '').get('tab')
      let stay = null
      if (followed && now - followed.at < 5000 && matchScore(followed.to, pathname, search) >= 0) {
        stay = followed.label
        followed = null
      } else if (last && last.path === pathname && last.tab === tab) {
        stay = last.label
      }
      const found = whereAmI(sections, pathname, search, stay)
      last = found ? { label: found.label, path: pathname, tab } : null
      return found
    },
  }
}

// The pages of the family you are in, each with whether it is the one open:
// [] when the item has none. When none matches the address exactly (Over
// time before it has opened anyone), the one on the same path is.
export function familyOf(here, pathname, search) {
  const pages = here?.item?.pages || []
  // A page the menu doesn't list (fix 117) isn't one of the family's tabs.
  if (pages.length < 2 || here.under) return []
  const scores = pages.map((pg) => matchScore(pg.to, pathname, search))
  const top = Math.max(...scores)
  const samePath = pages.findIndex((pg) => split(pg.to)[0] === pathname)
  return pages.map((pg, i) => ({ ...pg, current: top >= 0 ? scores[i] === top : i === samePath }))
}

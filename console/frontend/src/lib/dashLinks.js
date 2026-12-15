// Where each Dashboard figure leads, for whoever is looking (fix 51). Pure,
// so it can be tested without a browser: the Dashboard passes what it knows.
// A figure with nowhere to go for this person stays plain text, so no link
// ever leads to a page they would be refused. (The server checks every
// request anyway; this only decides what is offered.)

// As the Dashboard counts "failed or hit a limit".
export const FAILED = ['FAILED', 'TIMEOUT', 'OUT_OF_MEMORY', 'NODE_FAIL']

function withQuery(path, params) {
  const s = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v != null && v !== '')).toString()
  return s ? `${path}?${s}` : path
}

// 'staff' (admins and operators), 'pi' (leads a lab), or 'viewer'.
export function roleKind({ staff, labs } = {}) {
  if (staff) return 'staff'
  return (labs || []).length ? 'pi' : 'viewer'
}

// The "Now" tiles. Everyone has the Nodes page; a non-staff person sees the
// nodes' state, not their jobs.
export function nowLink(kind) {
  switch (kind) {
    case 'nodes': return '/nodes'
    case 'cpu': return withQuery('/nodes', { sort: 'cpu' })
    case 'memory': return withQuery('/nodes', { sort: 'memory' })
    case 'gpu': return withQuery('/nodes', { only: 'gpu' })
    case 'unavailable': return withQuery('/nodes', { only: 'unavailable' })
    default: return null
  }
}

// One unavailable node: the Nodes page opens it for staff and points it out
// to everyone else (what runs on it is other people's work).
export function nodeLink(u) {
  if (!u?.node) return null
  // A database that doesn't say which site a node is at calls it "unknown".
  return withQuery('/nodes', { cluster: u.site && u.site !== 'unknown' ? u.site : null, node: u.node })
}

const at = (s) => `${s.server}:${s.path}`

// A filesystem row: who holds its space, where this person may look.
//   whole: servers a PI sees in full (their labs' own)
//   lab:   'server:path's where the PI's members hold space
//   mine:  'server:path's where this person holds space
export function storageLink(row, { role, whole, lab, mine } = {}) {
  const s = row?.space
  if (!s?.server || !s.path) return null
  const where = { tab: 'storage', server: s.server, path: s.path }
  if (role === 'staff') return withQuery('/diagnostics', where)
  if (role === 'pi') {
    if (whole?.has(s.server)) return withQuery('/lab', where)
    if (lab?.has(at(s))) return withQuery('/lab', { tab: 'storage' })
  }
  if (mine?.has(at(s))) return '/storage#your-storage'
  return null
}

export function storageTitle(row, to) {
  if (!to || !row?.space) return undefined
  const s = at(row.space)
  if (to.startsWith('/storage')) return `Your space on ${s}`
  if (to === '/lab?tab=storage') return `Your lab members' space on ${s}`
  return `Who holds the space on ${s}`
}

// Jobs that ended in the window: the Explain list, which shows staff
// everyone's, a PI their labs' members' and anyone else their own.
export function jobsLink({ states, days } = {}) {
  return withQuery('/edu/explain', { state: states?.length ? states.join(',') : null, days })
}

// One cluster's jobs that ended in the window, some way or any (fix 115:
// Systems and busy times' Jobs and Failure rate). Whose, as jobsLink.
export function clusterJobsLink({ cluster, states, days } = {}) {
  return withQuery('/edu/explain', { cluster, state: states?.length ? states.join(',') : null, days })
}

// Who submitted on a cluster (fix 115): a person's page as the role may open
// it. Staff open anyone's Over time, a PI their labs' members' (the server
// names only those), anyone else only their own: How I'm doing.
export function personLink(person, { role, me } = {}) {
  if (!person) return null
  if (person === me) return '/me'
  if (role === 'staff' || role === 'pi') return withQuery('/edu/trajectory', { user: person })
  return null
}

// The sentence under a cluster's people list: how many are named, how many not.
export function peopleNote(shown, others, role) {
  if (!others) return null
  const them = others === 1 ? '1 other person' : `${others} other people`
  if (role === 'staff') return `and ${them}`
  return role === 'pi' ? `and ${them}, outside your labs` : `and ${them}`
}

export function jobsTitle(role, what) {
  const whose = role === 'staff' ? 'the jobs' : role === 'pi' ? "your lab's jobs" : 'your jobs'
  return `${what}: ${whose}, on Explain`
}

// The ways a job can fail or hit a limit, as the Dashboard counts them, in
// the order they are named (fix 52). What to change differs: memory and time
// are a request to raise; an error is the job's own; a node failure nobody's.
//   label: in the table; help: what it means; ended: "jobs that ..."
export const FAILED_KINDS = [
  { state: 'OUT_OF_MEMORY', label: 'out of memory', ended: 'ran out of memory',
    help: 'used more memory than it asked for, and Slurm stopped it' },
  { state: 'TIMEOUT', label: 'time limit', ended: 'hit their time limit',
    help: 'ran past the time it asked for' },
  { state: 'FAILED', label: 'error', ended: 'stopped with an error',
    help: 'its program stopped with an error (a non-zero exit code)' },
  { state: 'NODE_FAIL', label: 'node failure', ended: 'lost their node',
    help: 'the node it ran on failed under it' },
]

// One person's failures, the kinds with any: [{ state, label, count }].
export function failureSplit(byState) {
  return FAILED_KINDS
    .map((k) => ({ state: k.state, label: k.label, count: Number(byState?.[k.state]) || 0 }))
    .filter((k) => k.count > 0)
}

// One person's jobs that ended some way in the window, on Explain. Staff may
// open anyone's; a PI their labs' members' (and their own); anyone else only
// their own. Anyone else's stays plain text: Explain would show them nothing.
//   me:      the person looking
//   members: the people a PI's labs hold, when known
export function personJobsLink({ person, states, days } = {}, { role, me, members } = {}) {
  if (!person) return null
  const may = role === 'staff' || person === me || (role === 'pi' && !!members?.has(person))
  if (!may) return null
  return withQuery('/edu/explain', {
    state: states?.length ? states.join(',') : null, days, user_name: person })
}

export function personJobsTitle(person, what) {
  return `${person}'s jobs that ${what}, on Explain`
}

// Used against requested: Recommendations (non-staff see their own, a PI
// their labs' too, as the page already scopes it).
export const efficiencyLink = () => '/edu/recommendations'

// The median person's proficiency: everyone's on People over time (staff:
// everyone, scored; fix 66), your own on Trajectory.
export const proficiencyLink = () => '/edu/trajectory'

// The cloud pages are for staff.
export const cloudLink = (role) => (role === 'staff' ? '/cloud' : null)

// The orders the Nodes page offers (fix 53; cpu and memory since fix 51),
// each said in words as the Dashboard's boxes say theirs. "Given to jobs" is
// what Slurm handed out; load and GPU busy are what is being done.
const fullest = (d) => Math.max(-1, ...(d || []).map((x) => x.used_percent ?? -1))
const STATE_ORDER = { down: 0, allocated: 1, mixed: 2, idle: 3 }
const desc = (f) => (a, b) => (f(b) ?? -1) - (f(a) ?? -1)
export const NODE_SORTS = [
  { id: 'name', label: 'Name', words: 'by name' },
  { id: 'memory', label: 'Memory given to jobs', words: 'most memory given to jobs first',
    cmp: desc((n) => n.memory_alloc_percent) },
  { id: 'cpu', label: 'CPUs given to jobs', words: 'busiest cores first (share given to jobs)',
    cmp: desc((n) => n.cpu_alloc_percent) },
  { id: 'load', label: 'Load per CPU', words: 'highest load per CPU first (what the jobs are doing)',
    cmp: desc((n) => n.load_per_cpu) },
  { id: 'gpu', label: 'GPU busy', words: 'busiest GPUs first (nodes without GPUs last)',
    cmp: desc((n) => n.gpu_busy_percent) },
  { id: 'disk', label: 'Local disk', words: 'fullest local disk first',
    cmp: desc((n) => fullest(n.disks)) },
  { id: 'state', label: 'State', words: 'down and drained first, then busy, mixed, idle',
    cmp: (a, b) => (STATE_ORDER[a.bucket] ?? 4) - (STATE_ORDER[b.bucket] ?? 4) },
  { id: 'size', label: 'Size', words: 'most memory first, then most CPUs',
    cmp: (a, b) => (b.memory_gb ?? 0) - (a.memory_gb ?? 0) || (b.cpus_total ?? 0) - (a.cpus_total ?? 0) },
]
const SORT_IDS = NODE_SORTS.map((x) => x.id).filter((id) => id !== 'name')

// The Nodes page's own reading of these links.
export function nodesView(params) {
  const get = (k) => (typeof params?.get === 'function' ? params.get(k) : params?.[k]) || null
  const only = ['gpu', 'unavailable'].includes(get('only')) ? get('only') : null
  const sort = SORT_IDS.includes(get('sort')) ? get('sort') : null
  return { only, sort, cluster: get('cluster'), node: get('node') }
}

// Nodes as the view asks: only some, in some order (ties keep the name
// order). A node still shows its cluster's place in the list.
export function shownNodes(nodes, { only, sort } = {}) {
  let out = nodes || []
  if (only === 'gpu') out = out.filter((n) => n.is_gpu)
  if (only === 'unavailable') out = out.filter((n) => n.bucket === 'down' || n.healthy === false)
  const by = NODE_SORTS.find((x) => x.id === sort)?.cmp
  if (by) out = [...out].sort(by)
  return out
}

// A cluster named as the Dashboard names it (its site) or as Slurm does.
export const isCluster = (c, name) => !name || c.cluster === name || c.site === name

export function viewLabel({ only, sort, cluster }) {
  const parts = []
  if (only === 'gpu') parts.push('GPU nodes')
  if (only === 'unavailable') parts.push('nodes that are down, drained or failing a check')
  if (cluster) parts.push(`on ${cluster}`)
  const order = NODE_SORTS.find((x) => x.id === sort && x.id !== 'name')
  if (order) parts.push(order.words)
  return parts.join(' · ')
}

// ── Click-through from the other pages (fix 53) ──

// Diagnostics, its Workstations tab, one site's (and one machine) opened.
export function workstationsLink({ site, host } = {}) {
  return withQuery('/diagnostics', { tab: 'workstations', site, host })
}

// An Infrastructure card: a cluster's nodes (everyone has the Nodes page);
// an interactive server's sessions (staff: they name people); the
// workstations on Diagnostics for staff, a PI's own on My Lab.
export function sourceLink(src, role) {
  if (!src?.kind) return null
  if (src.kind === 'cluster') return src.name ? withQuery('/nodes', { cluster: src.name }) : '/nodes'
  if (src.kind === 'interactive') return role === 'staff' ? '/interactive' : null
  if (src.kind === 'workstation_fleet') {
    if (role === 'staff') return workstationsLink()
    if (role === 'pi') return '/lab?tab=workstations'
  }
  return null
}

export function sourceTitle(src, to) {
  if (!to) return undefined
  if (src.kind === 'cluster') return `${src.name}'s nodes`
  if (src.kind === 'interactive') return `Sessions on ${src.name}`
  return to.startsWith('/lab') ? "Your lab's workstations" : 'Each workstation, on Diagnostics'
}

// A machine in "When it's busiest" (kind cluster | interactive |
// workstations, as BusyTimes lists them): the same places as its card. A PI
// is shown only their labs' workstations there, so My Lab has them all.
export function busyLink(m, role) {
  const e = m?.entry || {}
  if (m?.kind === 'cluster') return sourceLink({ kind: 'cluster', name: e.site }, role)
  if (m?.kind === 'interactive') return sourceLink({ kind: 'interactive' }, role)
  if (m?.kind === 'workstations') {
    if (role === 'staff') return workstationsLink({ site: e.lab ? null : e.site })
    if (role === 'pi' && e.lab) return '/lab?tab=workstations'
  }
  return null
}

export function busyLinkWords(m, to) {
  if (!to) return null
  if (m.kind === 'cluster') return 'Its nodes, on Nodes'
  if (m.kind === 'interactive') return 'Who is on it now, on Interactive'
  return to.startsWith('/lab') ? 'Each machine, on My Lab' : 'Each machine, on Diagnostics'
}

// A site on the Sites page (admins): a cluster's nodes, a workstation
// site's machines.
export function siteLink(site) {
  if (!site?.name || site.removed) return null
  if (site.kind === 'hpc') return withQuery('/nodes', { cluster: site.name })
  if (site.kind === 'workstation') return workstationsLink({ site: site.name })
  return null
}

// A filesystem the storage script doesn't read (a machine's own disk): its
// history, on Diagnostics > Storage, for staff. The others' rows stay plain:
// the history is the Dashboard's own numbers, day by day.
export function filesystemLink(row, role) {
  if (role !== 'staff' || !row?.path) return null
  return withQuery('/diagnostics', { tab: 'storage', site: row.site, fs: row.path })
}

// An alert's subject (fix 53), as far as the role can follow it. The Alerts
// page is staff's; the server leaves a person's alert out for anyone else.
export function alertLink(alert, { role = 'staff', admin = false, me } = {}) {
  const c = alert?.concerns
  if (!c?.kind) return null
  const site = c.site && c.site !== 'unknown' ? c.site : null
  switch (c.kind) {
    case 'node': return nodeLink({ site, node: c.node })
    case 'nodes': return withQuery('/nodes', { only: 'unavailable', cluster: site })
    case 'gpu': return withQuery('/nodes', { only: 'gpu', cluster: site, sort: 'gpu' })
    case 'filesystem': return role === 'staff' && c.paths?.length
      ? withQuery('/diagnostics', { tab: 'storage', site, fs: c.paths[0] }) : null
    case 'storage_server': return role === 'staff'
      ? withQuery('/diagnostics', { tab: 'storage', server: c.host }) : null
    case 'workstation': return role === 'staff' ? workstationsLink({ site, host: c.host }) : null
    case 'network': return role === 'staff' ? '/network' : null
    case 'person': return personJobsLink({ person: c.user, states: FAILED, days: c.days },
      { role, me })
    case 'oom': return jobsLink({ states: ['OUT_OF_MEMORY'], days: c.days })
    case 'site': return admin ? '/sites' : null
    default: return null
  }
}

export function alertLinkWords(alert) {
  switch (alert?.concerns?.kind) {
    case 'node': return 'The node, on Nodes'
    case 'nodes': return 'The drained nodes, on Nodes'
    case 'gpu': return 'The GPU nodes, busiest first'
    case 'filesystem': return 'Its history, on Diagnostics > Storage'
    case 'storage_server': return 'The server, on Diagnostics > Storage'
    case 'workstation': return 'The machine, on Diagnostics > Workstations'
    case 'network': return 'The network checks'
    case 'person': return 'Their failed jobs, on Explain'
    case 'oom': return 'The jobs that ran out of memory, on Explain'
    case 'site': return "The site's syncs, on Sites"
    default: return null
  }
}

// ── Insights: signals in an order that means something (fix 53) ──

export const SEVERITY_RANK = { critical: 0, warning: 1, notice: 2, info: 3 }

// What each kind of signal is about (nomad.insights' SignalType).
export const SIGNAL_KINDS = [
  { id: 'jobs', label: 'Jobs and queue', types: ['jobs', 'queue', 'tessera'] },
  { id: 'storage', label: 'Storage', types: ['disk', 'derivative'] },
  { id: 'nodes', label: 'Nodes and memory', types: ['nodes', 'memory'] },
  { id: 'gpu', label: 'GPUs', types: ['gpu'] },
  { id: 'people', label: 'Shared hosts and sessions', types: ['per_user', 'interactive'] },
  { id: 'network', label: 'Network', types: ['network'] },
  { id: 'alerts', label: 'Alerts', types: ['alert'] },
  { id: 'patterns', label: 'Usage patterns', types: ['dynamics'] },
  { id: 'cloud', label: 'Cloud', types: ['cloud'] },
  { id: 'data', label: 'Data collection', types: ['data'] },
]

export function signalKind(signal) {
  const t = String(signal?.type || '').toLowerCase()
  return SIGNAL_KINDS.find((k) => k.types.includes(t)) || { id: 'other', label: 'Other', types: [] }
}

// by 'severity': worst first, then by kind; by 'kind': a group per kind
// (the kind with the worst signal first), worst first within each.
export function signalGroups(signals, by = 'severity') {
  const rank = (s) => SEVERITY_RANK[s.severity] ?? 4
  const kindAt = (s) => {
    const i = SIGNAL_KINDS.findIndex((k) => k.id === signalKind(s).id)
    return i < 0 ? SIGNAL_KINDS.length : i
  }
  const list = (signals || []).map((s, i) => ({ s, i }))
  if (by === 'kind') {
    const groups = {}
    for (const x of list) (groups[signalKind(x.s).id] ||= { kind: signalKind(x.s), items: [] }).items.push(x)
    return Object.values(groups)
      .map((g) => ({ label: g.kind.label, signals: g.items
        .sort((a, b) => rank(a.s) - rank(b.s) || a.i - b.i).map((x) => x.s) }))
      .sort((a, b) => rank(a.signals[0]) - rank(b.signals[0])
        || kindAt(a.signals[0]) - kindAt(b.signals[0]))
  }
  const ordered = list.sort((a, b) => rank(a.s) - rank(b.s) || kindAt(a.s) - kindAt(b.s) || a.i - b.i)
  const groups = []
  for (const { s } of ordered) {
    const label = s.severity ? s.severity[0].toUpperCase() + s.severity.slice(1) : 'Other'
    if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, signals: [] })
    groups[groups.length - 1].signals.push(s)
  }
  return groups
}

// ── Labs: those with jobs first, the rest folded away (fix 53, as Groups) ──

export function labJobs(lab) {
  return (lab?.each || []).reduce((n, r) => n + (Number(r.finished) || 0), 0)
}

// A lab nothing is known about (no members' rows, no count: an older nomad)
// is never called idle.
export function labsByActivity(labs) {
  const busyNow = (lab) => (lab?.each || []).some((r) => r.running || r.pending)
  const unknown = (lab) => !lab?.each && lab?.members?.ran_jobs == null
  // A lab with something that needs attention (storage full, a machine not
  // reporting) is shown, jobs or not (fix 64).
  // The headline counts those apart (needsOnly): they didn't run jobs. Who
  // holds the most data is there to know, not to act on: it unfolds nothing.
  const needs = (lab) => (lab?.attention || []).some((i) => i.kind !== 'data')
  const ran = (l) => labJobs(l) > 0 || (l.members?.ran_jobs || 0) > 0 || busyNow(l) || unknown(l)
  const active = (labs || []).filter((l) => ran(l) || needs(l))
    .sort((a, b) => labJobs(b) - labJobs(a) || String(a.name).localeCompare(String(b.name)))
  const idle = (labs || []).filter((l) => !active.includes(l))
  const needsOnly = active.filter((l) => !ran(l)).length
  return { active, idle, needsOnly }
}

// How Labs lists the labs that ran jobs (fix 68): by name to begin with
// (João: looked up by name), or most jobs, or most needing attention (what
// needs acting on, not who holds the most data); ties by name.
export const LAB_SORTS = [
  { key: 'name', label: 'Name (A–Z)' },
  { key: 'jobs', label: 'Most jobs' },
  { key: 'attention', label: 'Most needing attention' },
]
export function sortLabs(labs, key = 'name') {
  const byName = (a, b) => String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' })
  const needs = (l) => (l?.attention || []).filter((i) => i.kind !== 'data').length
  const by = key === 'jobs' ? (a, b) => labJobs(b) - labJobs(a) || byName(a, b)
    : key === 'attention' ? (a, b) => needs(b) - needs(a) || byName(a, b)
      : byName
  return [...(labs || [])].sort(by)
}

// Needs attention, folded (fix 64): the first `per` items of each kind, in
// nomad's order, so a lab with many jobs out of memory still shows what its
// storage says; the rest behind "N more".
export function attentionShown(items, per = 2) {
  const seen = {}
  const shown = []
  const rest = []
  for (const i of items || []) {
    seen[i.kind] = (seen[i.kind] || 0) + 1
    ;(seen[i.kind] <= per ? shown : rest).push(i)
  }
  return { shown, rest: rest.length }
}

// A lab's members (fix 55): those with jobs in the window or running or
// waiting now, most jobs first; the rest, by NetID, to be folded away as on
// Groups and Labs.
export function membersByActivity(each) {
  const busy = (r) => (r.finished || 0) > 0 || (r.core_hours || 0) > 0 || r.running || r.pending
  const active = (each || []).filter(busy)
    .sort((a, b) => (b.finished || 0) - (a.finished || 0) || (b.core_hours || 0) - (a.core_hours || 0)
      || String(a.user).localeCompare(String(b.user)))
  const idle = (each || []).filter((r) => !busy(r)).sort((a, b) => String(a.user).localeCompare(String(b.user)))
  return { active, idle }
}

// A person's full Recommendations, from their Trajectory (fix 53).
export function recommendationsLink(person) {
  return withQuery('/edu/recommendations', { user: person })
}

// A finding's title as a sentence ("gpu_jobs_out_of_memory" → "GPU jobs out of
// memory"): the page rules' headings in sentence case, acronyms kept whole.
const ACRONYMS = { gpu: 'GPU', gpus: 'GPUs', cpu: 'CPU', cpus: 'CPUs', nfs: 'NFS', io: 'I/O', mpi: 'MPI', oom: 'OOM', nic: 'NIC', ib: 'IB' }
export function findingTitle(title) {
  const words = String(title ?? '').replace(/_/g, ' ').trim().split(/\s+/).filter(Boolean)
    .map((w) => ACRONYMS[w.toLowerCase()] || w.toLowerCase())
  if (words.length && !ACRONYMS[words[0].toLowerCase()]) words[0] = words[0][0].toUpperCase() + words[0].slice(1)
  return words.join(' ')
}

// Worst first, the quieter signals (notice, info) apart: a page shows the
// critical and warning ones and the others on a click (the page rules).
export const QUIET = new Set(['notice', 'info'])
export const quietCount = (signals) => (signals || []).filter((s) => QUIET.has(s.severity)).length

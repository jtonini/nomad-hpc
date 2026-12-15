// node --test frontend/src/lib/dashLinks.test.mjs  (fix 51; no dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  attentionShown, FAILED, FAILED_KINDS, NODE_SORTS, SIGNAL_KINDS, alertLink, alertLinkWords, busyLink, busyLinkWords,
  cloudLink, efficiencyLink,
  failureSplit, filesystemLink, isCluster, jobsLink, jobsTitle, labJobs, labsByActivity, membersByActivity, nodeLink, nodesView,
  LAB_SORTS, sortLabs,
  nowLink, personJobsLink, personJobsTitle, proficiencyLink, recommendationsLink, roleKind, shownNodes,
  signalGroups, signalKind, siteLink, sourceLink, sourceTitle, storageLink, storageTitle, viewLabel,
  workstationsLink, findingTitle, quietCount,
} from './dashLinks.js'

const ROLES = ['staff', 'pi', 'viewer']

test('who is looking', () => {
  assert.equal(roleKind({ staff: true, labs: ['Lab A'] }), 'staff')
  assert.equal(roleKind({ staff: false, labs: ['Lab A'] }), 'pi')
  assert.equal(roleKind({ staff: false, labs: [] }), 'viewer')
  assert.equal(roleKind(), 'viewer')
})

test('the Now tiles go to Nodes, for every role', () => {
  assert.equal(nowLink('nodes'), '/nodes')
  assert.equal(nowLink('cpu'), '/nodes?sort=cpu')
  assert.equal(nowLink('memory'), '/nodes?sort=memory')
  assert.equal(nowLink('gpu'), '/nodes?only=gpu')
  assert.equal(nowLink('unavailable'), '/nodes?only=unavailable')
  assert.equal(nowLink('planets'), null)
})

test('an unavailable node: named by its site and its name, escaped', () => {
  assert.equal(nodeLink({ site: 'c1', node: 'node01' }), '/nodes?cluster=c1&node=node01')
  assert.equal(nodeLink({ site: 'c 1', node: 'n&1' }), '/nodes?cluster=c+1&node=n%261')
  assert.equal(nodeLink({ site: 'c1' }), null)
  assert.equal(nodeLink({ site: 'unknown', node: 'n1' }), '/nodes?node=n1')
  assert.equal(nodeLink({ node: 'n1' }), '/nodes?node=n1')
})

test('a storage row, by role', () => {
  const row = { site: 'c1', path: '/home', space: { server: 'fs1', path: '/home' } }
  const own = { site: 'lab', path: '/mnt/lab', space: { server: 'nas2', path: '/mnt/lab' } }
  const none = { site: 'c1', path: '/tmp', space: null }
  const whole = new Set(['nas2'])
  const lab = new Set(['fs1:/home'])
  const mine = new Set(['fs1:/home'])
  // Staff: Diagnostics > Storage, that server and path opened.
  assert.equal(storageLink(row, { role: 'staff' }), '/diagnostics?tab=storage&server=fs1&path=%2Fhome')
  assert.equal(storageLink(none, { role: 'staff' }), null)
  // A PI: their labs' own server in full; elsewhere their members' space.
  assert.equal(storageLink(own, { role: 'pi', whole, lab, mine }), '/lab?tab=storage&server=nas2&path=%2Fmnt%2Flab')
  assert.equal(storageLink(row, { role: 'pi', whole, lab, mine }), '/lab?tab=storage')
  // ... and their own, when none of their members holds space there.
  assert.equal(storageLink(row, { role: 'pi', whole, lab: new Set(), mine }), '/storage#your-storage')
  assert.equal(storageLink(row, { role: 'pi', whole: new Set(), lab: new Set(), mine: new Set() }), null)
  // A viewer: their own space there, or nothing.
  assert.equal(storageLink(row, { role: 'viewer', mine }), '/storage#your-storage')
  assert.equal(storageLink(own, { role: 'viewer', mine }), null)
  // A viewer never gets a server's holders, even if told it is whole.
  assert.equal(storageLink(own, { role: 'viewer', whole, lab, mine: new Set() }), null)
  for (const role of ROLES) assert.equal(storageLink(none, { role, whole, lab, mine }), null)
  assert.equal(storageTitle(row, '/storage#your-storage'), 'Your space on fs1:/home')
  assert.equal(storageTitle(row, '/lab?tab=storage'), "Your lab members' space on fs1:/home")
  assert.equal(storageTitle(row, '/diagnostics?tab=storage&server=fs1&path=%2Fhome'), 'Who holds the space on fs1:/home')
  assert.equal(storageTitle(row, null), undefined)
})

test('jobs that ended: Explain, filtered; whose it shows depends on the role', () => {
  assert.equal(jobsLink({ days: 30 }), '/edu/explain?days=30')
  assert.equal(jobsLink({ states: ['TIMEOUT'], days: 7 }), '/edu/explain?state=TIMEOUT&days=7')
  assert.equal(jobsLink({ states: FAILED, days: 90 }),
               '/edu/explain?state=FAILED%2CTIMEOUT%2COUT_OF_MEMORY%2CNODE_FAIL&days=90')
  assert.match(jobsTitle('staff', 'FAILED'), /the jobs/)
  assert.match(jobsTitle('pi', 'FAILED'), /your lab's jobs/)
  assert.match(jobsTitle('viewer', 'FAILED'), /your jobs/)
})

test('pages a viewer cannot open are not offered', () => {
  assert.equal(proficiencyLink('staff'), '/edu/trajectory')
  assert.equal(proficiencyLink('pi'), '/edu/trajectory')
  assert.equal(proficiencyLink('viewer'), '/edu/trajectory')
  assert.equal(cloudLink('staff'), '/cloud')
  assert.equal(cloudLink('pi'), null)
  assert.equal(cloudLink('viewer'), null)
  assert.equal(efficiencyLink(), '/edu/recommendations')
  // Every link a non-staff person can be given is a page they have.
  const theirs = ['/nodes', '/me', '/storage', '/home', '/lab', '/edu/explain', '/edu/trajectory', '/edu/recommendations']
  const row = { space: { server: 'fs1', path: '/home' } }
  for (const role of ['pi', 'viewer']) {
    const links = [
      nowLink('nodes'), nowLink('gpu'), nodeLink({ site: 'c1', node: 'n1' }),
      storageLink(row, { role, whole: new Set(['fs1']), lab: new Set(['fs1:/home']), mine: new Set(['fs1:/home']) }),
      jobsLink({ days: 30 }), efficiencyLink(), proficiencyLink(role), cloudLink(role),
    ].filter(Boolean)
    for (const l of links) {
      assert.ok(theirs.some((p) => l === p || l.startsWith(`${p}?`) || l.startsWith(`${p}#`)), `${role}: ${l}`)
    }
  }
})

test('the Nodes page reads the link back', () => {
  const v = nodesView(new URLSearchParams('only=gpu&sort=memory&cluster=c1&node=n1'))
  assert.deepEqual(v, { only: 'gpu', sort: 'memory', cluster: 'c1', node: 'n1' })
  assert.deepEqual(nodesView(new URLSearchParams('only=everything&sort=name')),
                   { only: null, sort: null, cluster: null, node: null })
  const nodes = [
    { name: 'a', is_gpu: false, bucket: 'idle', healthy: true, cpu_alloc_percent: 10, memory_alloc_percent: 90 },
    { name: 'b', is_gpu: true, bucket: 'down', healthy: false, cpu_alloc_percent: 50, memory_alloc_percent: 5 },
    { name: 'c', is_gpu: true, bucket: 'mixed', healthy: true, cpu_alloc_percent: 80, memory_alloc_percent: 40 },
  ]
  assert.deepEqual(shownNodes(nodes, { only: 'gpu' }).map((n) => n.name), ['b', 'c'])
  assert.deepEqual(shownNodes(nodes, { only: 'unavailable' }).map((n) => n.name), ['b'])
  assert.deepEqual(shownNodes(nodes, { sort: 'cpu' }).map((n) => n.name), ['c', 'b', 'a'])
  assert.deepEqual(shownNodes(nodes, { sort: 'memory' }).map((n) => n.name), ['a', 'c', 'b'])
  assert.deepEqual(shownNodes(nodes, {}).map((n) => n.name), ['a', 'b', 'c'])
  assert.ok(isCluster({ cluster: 'slurmname', site: 'c1' }, 'c1'))
  assert.ok(isCluster({ cluster: 'c1', site: null }, 'c1'))
  assert.ok(!isCluster({ cluster: 'c2', site: 'c2' }, 'c1'))
  assert.ok(isCluster({ cluster: 'c2' }, null))
  assert.equal(viewLabel({ only: 'gpu', sort: 'cpu', cluster: 'c1' }),
               'GPU nodes · on c1 · busiest cores first (share given to jobs)')
})

// Fix 52: which way each person's jobs failed, and whose may be opened.
test('the kinds of failure are the states the Dashboard counts, each named once', () => {
  assert.deepEqual(FAILED_KINDS.map((k) => k.state).sort(), [...FAILED].sort())
  assert.deepEqual(FAILED_KINDS.map((k) => k.label), ['out of memory', 'time limit', 'error', 'node failure'])
  for (const k of FAILED_KINDS) assert.ok(k.help.length > 10 && k.ended.length > 5, k.state)
})

test("a person's failures: only the kinds with any, in the order they are named", () => {
  assert.deepEqual(failureSplit({ FAILED: 3, TIMEOUT: 7, OUT_OF_MEMORY: 70, NODE_FAIL: 0 }), [
    { state: 'OUT_OF_MEMORY', label: 'out of memory', count: 70 },
    { state: 'TIMEOUT', label: 'time limit', count: 7 },
    { state: 'FAILED', label: 'error', count: 3 },
  ])
  assert.deepEqual(failureSplit({ NODE_FAIL: 1 }), [{ state: 'NODE_FAIL', label: 'node failure', count: 1 }])
  // An older server that sends no split: nothing to show, not zeros.
  assert.deepEqual(failureSplit(undefined), [])
  assert.deepEqual(failureSplit({ CANCELLED: 4 }), [])
})

test("a person's failed jobs: staff anyone's, a PI their members', anyone else their own", () => {
  const want = '/edu/explain?state=OUT_OF_MEMORY&days=30&user_name=alice'
  const ask = { person: 'alice', states: ['OUT_OF_MEMORY'], days: 30 }
  assert.equal(personJobsLink(ask, { role: 'staff', me: 'adm' }), want)
  assert.equal(personJobsLink(ask, { role: 'pi', me: 'diana', members: new Set(['alice', 'bob']) }), want)
  assert.equal(personJobsLink(ask, { role: 'pi', me: 'diana', members: new Set(['bob']) }), null)
  assert.equal(personJobsLink(ask, { role: 'pi', me: 'diana' }), null)
  assert.equal(personJobsLink(ask, { role: 'viewer', me: 'alice' }), want)
  assert.equal(personJobsLink(ask, { role: 'viewer', me: 'bob' }), null)
  // A PI's own jobs are their own, lab or not.
  assert.equal(personJobsLink({ ...ask, person: 'diana' }, { role: 'pi', me: 'diana', members: new Set() }),
    '/edu/explain?state=OUT_OF_MEMORY&days=30&user_name=diana')
  // Every failed state at once, as the count does; a name is escaped.
  assert.equal(personJobsLink({ person: 'a b&c', states: FAILED, days: 7 }, { role: 'staff' }),
    '/edu/explain?state=FAILED%2CTIMEOUT%2COUT_OF_MEMORY%2CNODE_FAIL&days=7&user_name=a+b%26c')
  // Nobody named, or nobody looking: no link.
  assert.equal(personJobsLink({ states: FAILED, days: 7 }, { role: 'staff' }), null)
  assert.equal(personJobsLink(ask), null)
  for (const role of ROLES) assert.equal(personJobsLink(ask, { role, me: undefined }) !== null, role === 'staff')
})

test("a person's link says whose jobs it opens", () => {
  assert.equal(personJobsTitle('alice', 'ran out of memory'), "alice's jobs that ran out of memory, on Explain")
})


// ── fix 53 ──

test('Nodes: every order the menu offers is read back from the link, and said in words', () => {
  for (const o of NODE_SORTS) {
    const v = nodesView({ sort: o.id })
    if (o.id === 'name') assert.equal(v.sort, null)
    else {
      assert.equal(v.sort, o.id)
      assert.ok(viewLabel(v).includes(o.words), o.id)
    }
  }
  assert.equal(nodesView({ sort: 'evil' }).sort, null)
})

test('Nodes: each order sorts as it says', () => {
  const n = (name, o) => ({ name, bucket: 'idle', ...o })
  const nodes = [
    n('a', { memory_alloc_percent: 10, cpu_alloc_percent: 90, load_per_cpu: 0.2, is_gpu: true, gpu_busy_percent: 5,
             disks: [{ used_percent: 40 }], memory_gb: 256, cpus_total: 32 }),
    n('b', { memory_alloc_percent: 80, cpu_alloc_percent: 20, load_per_cpu: 1.4, bucket: 'down',
             disks: [{ used_percent: 97 }, { used_percent: 10 }], memory_gb: 512, cpus_total: 16 }),
    n('c', { memory_alloc_percent: 50, cpu_alloc_percent: 50, load_per_cpu: null, is_gpu: true, gpu_busy_percent: 75,
             bucket: 'mixed', memory_gb: 512, cpus_total: 64 }),
  ]
  const order = (sort) => shownNodes(nodes, { sort }).map((x) => x.name).join('')
  assert.equal(order('memory'), 'bca')
  assert.equal(order('cpu'), 'acb')
  assert.equal(order('load'), 'bac')          // no reading: last
  assert.equal(order('gpu'), 'cab')           // no GPU: last
  assert.equal(order('disk'), 'bac')
  assert.equal(order('state'), 'bca')         // down, mixed, idle
  assert.equal(order('size'), 'cba')          // memory, then CPUs
  assert.equal(order(null), 'abc')            // as the API sends them: by name
  assert.equal(nodes.map((x) => x.name).join(''), 'abc')   // not sorted in place
})

test('Infrastructure: a card opens its detail where the role may look', () => {
  const cluster = { kind: 'cluster', name: 'c1' }
  const inter = { kind: 'interactive', name: 'web' }
  const fleet = { kind: 'workstation_fleet', name: 'workstations' }
  for (const role of ['staff', 'pi', 'viewer']) assert.equal(sourceLink(cluster, role), '/nodes?cluster=c1')
  assert.equal(sourceLink(inter, 'staff'), '/interactive')
  assert.equal(sourceLink(inter, 'pi'), null)
  assert.equal(sourceLink(inter, 'viewer'), null)
  assert.equal(sourceLink(fleet, 'staff'), '/diagnostics?tab=workstations')
  assert.equal(sourceLink(fleet, 'pi'), '/lab?tab=workstations')
  assert.equal(sourceLink(fleet, 'viewer'), null)
  assert.equal(sourceLink({ kind: 'mystery' }, 'staff'), null)
  assert.equal(sourceTitle(cluster, '/nodes?cluster=c1'), "c1's nodes")
  assert.equal(sourceTitle(fleet, null), undefined)
  // "When it's busiest": each machine to the same places.
  const c = { kind: 'cluster', entry: { site: 'c1' } }
  const i = { kind: 'interactive', entry: { site: 's1', server: 'local' } }
  const lab = { kind: 'workstations', entry: { site: 'w1', lab: 'lab-a' } }
  const nolab = { kind: 'workstations', entry: { site: 'w1' } }
  for (const role of ROLES) assert.equal(busyLink(c, role), '/nodes?cluster=c1')
  assert.equal(busyLink(i, 'staff'), '/interactive')
  assert.equal(busyLink(i, 'pi'), null)
  assert.equal(busyLink(lab, 'staff'), '/diagnostics?tab=workstations')
  assert.equal(busyLink(nolab, 'staff'), '/diagnostics?tab=workstations&site=w1')
  assert.equal(busyLink(lab, 'pi'), '/lab?tab=workstations')
  assert.equal(busyLink(nolab, 'pi'), null)
  assert.equal(busyLink(lab, 'viewer'), null)
  assert.equal(busyLinkWords(lab, '/lab?tab=workstations'), 'Each machine, on My Lab')
  assert.equal(busyLinkWords(lab, null), null)
})

test('Sites: a cluster opens its nodes, a workstation site its machines', () => {
  assert.equal(siteLink({ name: 'c1', kind: 'hpc' }), '/nodes?cluster=c1')
  assert.equal(siteLink({ name: 'ws site', kind: 'workstation' }), '/diagnostics?tab=workstations&site=ws+site')
  assert.equal(siteLink({ name: 'gone', kind: 'hpc', removed: true }), null)
  assert.equal(siteLink({ name: 'x' }), null)
  assert.equal(workstationsLink({ site: 's', host: 'h1' }), '/diagnostics?tab=workstations&site=s&host=h1')
})

test("Dashboard: a machine's own disk opens its history, for staff", () => {
  const row = { site: 'web', path: '/home', space: null }
  assert.equal(filesystemLink(row, 'staff'), '/diagnostics?tab=storage&site=web&fs=%2Fhome')
  assert.equal(filesystemLink(row, 'pi'), null)
  assert.equal(filesystemLink(row, 'viewer'), null)
})

test('Alerts: each opens what it is about, as far as the role can follow', () => {
  const a = (concerns) => ({ concerns })
  assert.equal(alertLink(a({ kind: 'node', site: 'c1', node: 'n1' })), '/nodes?cluster=c1&node=n1')
  assert.equal(alertLink(a({ kind: 'nodes', site: 'c1', nodes: ['n1', 'n2'] })), '/nodes?only=unavailable&cluster=c1')
  assert.equal(alertLink(a({ kind: 'gpu', site: 'c1' })), '/nodes?only=gpu&cluster=c1&sort=gpu')
  assert.equal(alertLink(a({ kind: 'filesystem', site: 'c1', paths: ['/home', '/scratch'] })),
    '/diagnostics?tab=storage&site=c1&fs=%2Fhome')
  assert.equal(alertLink(a({ kind: 'storage_server', site: 'c1', host: 'fs1' })), '/diagnostics?tab=storage&server=fs1')
  assert.equal(alertLink(a({ kind: 'workstation', site: 'lab', host: 'ws1' })),
    '/diagnostics?tab=workstations&site=lab&host=ws1')
  assert.equal(alertLink(a({ kind: 'network', site: 'c1' })), '/network')
  assert.equal(alertLink(a({ kind: 'person', site: 'c1', user: 'alice', days: 7 })),
    '/edu/explain?state=FAILED%2CTIMEOUT%2COUT_OF_MEMORY%2CNODE_FAIL&days=7&user_name=alice')
  assert.equal(alertLink(a({ kind: 'oom', site: 'c1', days: 7 })), '/edu/explain?state=OUT_OF_MEMORY&days=7')
  // Sites is for admins; an operator gets no link there.
  assert.equal(alertLink(a({ kind: 'site', site: 'c1' }), { admin: true }), '/sites')
  assert.equal(alertLink(a({ kind: 'site', site: 'c1' }), { admin: false }), null)
  // Staff pages are not offered to anyone else; a person's own jobs are.
  assert.equal(alertLink(a({ kind: 'filesystem', site: 'c1', paths: ['/home'] }), { role: 'viewer' }), null)
  assert.equal(alertLink(a({ kind: 'workstation', host: 'ws1' }), { role: 'pi' }), null)
  assert.equal(alertLink(a({ kind: 'person', user: 'alice', days: 7 }), { role: 'viewer', me: 'bob' }), null)
  assert.equal(alertLink(a({ kind: 'person', user: 'bob', days: 7 }), { role: 'viewer', me: 'bob' }) !== null, true)
  assert.equal(alertLink({}), null)
  assert.equal(alertLinkWords(a({ kind: 'filesystem' })), 'Its history, on Diagnostics > Storage')
})

test('Insights: worst first, then by kind; or a group per kind', () => {
  const s = (severity, type, n) => ({ severity, type, n })
  const sig = [s('notice', 'disk', 1), s('critical', 'gpu', 2), s('warning', 'jobs', 3), s('critical', 'jobs', 4),
               s('info', 'mystery', 5), s('warning', 'disk', 6)]
  const bySev = signalGroups(sig, 'severity')
  assert.deepEqual(bySev.map((g) => g.label), ['Critical', 'Warning', 'Notice', 'Info'])
  assert.deepEqual(bySev[0].signals.map((x) => x.n), [4, 2])      // jobs before GPUs
  assert.deepEqual(bySev[1].signals.map((x) => x.n), [3, 6])      // jobs before storage
  const byKind = signalGroups(sig, 'kind')
  assert.deepEqual(byKind.map((g) => g.label), ['Jobs and queue', 'GPUs', 'Storage', 'Other'])
  assert.deepEqual(byKind[0].signals.map((x) => x.n), [4, 3])
  assert.deepEqual(byKind[2].signals.map((x) => x.n), [6, 1])
  assert.equal(signalKind({ type: 'per_user' }).label, 'Shared hosts and sessions')
  assert.equal(new Set(SIGNAL_KINDS.flatMap((k) => k.types)).size, SIGNAL_KINDS.flatMap((k) => k.types).length)
  assert.deepEqual(signalGroups([], 'kind'), [])
})

test('Labs: those with jobs (or jobs now) first, most jobs first; the rest apart', () => {
  const lab = (name, each, ran = 0) => ({ name, each, members: { ran_jobs: ran } })
  const labs = [lab('Quiet', [{ finished: 0 }]), lab('Busy', [{ finished: 3 }, { finished: 9 }], 2),
                lab('Now', [{ finished: 0, running: 1 }]), lab('Some', [{ finished: 4 }], 1), lab('Empty', [])]
  const { active, idle } = labsByActivity(labs)
  assert.deepEqual(active.map((l) => l.name), ['Busy', 'Some', 'Now'])
  assert.deepEqual(idle.map((l) => l.name), ['Quiet', 'Empty'])
  assert.equal(labJobs(labs[1]), 12)
  // Nothing known (an older nomad: no rows, no count): not called idle.
  assert.equal(labsByActivity([{ name: 'Old', members: {} }]).idle.length, 0)
})

test("Trajectory: a person's full Recommendations", () => {
  assert.equal(recommendationsLink('alice'), '/edu/recommendations?user=alice')
  assert.equal(recommendationsLink('a b'), '/edu/recommendations?user=a+b')
})

test('a lab\'s members with no jobs are folded, the rest most jobs first (fix 55)', () => {
  const each = [
    { user: 'zed', finished: 0, core_hours: 0 },
    { user: 'amy', finished: 3, core_hours: 10 },
    { user: 'bo', finished: 0, core_hours: 0, running: 1 },
    { user: 'cy', finished: 9, core_hours: 1 },
    { user: 'al', finished: 0, core_hours: 0, pending: 0, running: 0 },
  ]
  const { active, idle } = membersByActivity(each)
  assert.deepEqual(active.map((r) => r.user), ['cy', 'amy', 'bo'])
  assert.deepEqual(idle.map((r) => r.user), ['al', 'zed'])
  assert.deepEqual(membersByActivity(undefined), { active: [], idle: [] })
})

test('a lab that needs attention is shown even with no jobs (fix 64)', () => {
  const quiet = { name: 'Quiet', each: [], members: { ran_jobs: 0 } }
  const full = { name: 'Full', each: [], members: { ran_jobs: 0 }, attention: [{ kind: 'storage', says: 'nas1 is 95% full.' }] }
  const busy = { name: 'Busy', each: [{ user: 'a', finished: 3 }], members: { ran_jobs: 1 },
                 attention: [{ kind: 'out_of_memory', says: 'a: 1 job ran out of memory' }] }
  const holds = { name: 'Holds', each: [], members: { ran_jobs: 0 }, attention: [{ kind: 'data', says: 'a holds 150 GB' }] }
  const { active, idle, needsOnly } = labsByActivity([quiet, full, busy, holds])
  assert.deepEqual(active.map((l) => l.name), ['Busy', 'Full'])
  assert.deepEqual(idle.map((l) => l.name), ['Quiet', 'Holds'])
  // the headline's "ran jobs" counts Busy only
  assert.equal(needsOnly, 1)
})

test('Needs attention shows two of each kind first (fix 64)', () => {
  const items = [
    ...['a', 'b', 'c'].map((u) => ({ kind: 'out_of_memory', user: u })),
    ...['a', 'b', 'c'].map((u) => ({ kind: 'timeout', user: u })),
    { kind: 'data', user: 'a' }, { kind: 'data', user: 'b' }, { kind: 'data', user: 'c' },
  ]
  const { shown, rest } = attentionShown(items)
  assert.deepEqual(shown.map((i) => `${i.kind}:${i.user}`),
    ['out_of_memory:a', 'out_of_memory:b', 'timeout:a', 'timeout:b', 'data:a', 'data:b'])
  assert.equal(rest, 3)
  assert.deepEqual(attentionShown(undefined), { shown: [], rest: 0 })
})

test('labs sort by name to begin with, or by jobs or attention (fix 68)', () => {
  const labs = [
    { name: 'beta', each: [{ finished: 5 }], attention: [{ kind: 'data' }] },
    { name: 'Alpha', each: [{ finished: 1 }], attention: [{ kind: 'timeout' }, { kind: 'quota' }] },
    { name: 'gamma', each: [{ finished: 9 }], attention: [] },
  ]
  assert.deepEqual(sortLabs(labs).map((l) => l.name), ['Alpha', 'beta', 'gamma'])
  assert.deepEqual(sortLabs(labs, 'jobs').map((l) => l.name), ['gamma', 'beta', 'Alpha'])
  assert.deepEqual(sortLabs(labs, 'attention').map((l) => l.name), ['Alpha', 'beta', 'gamma'])
  assert.deepEqual(LAB_SORTS.map((x) => x.key), ['name', 'jobs', 'attention'])
})

test('Systems and busy times: figures open what they count (fix 115)', async () => {
  const { clusterJobsLink, personLink, peopleNote } = await import('./dashLinks.js')
  assert.equal(clusterJobsLink({ cluster: 'hpc1', days: 30 }), '/edu/explain?cluster=hpc1&days=30')
  assert.equal(clusterJobsLink({ cluster: 'hpc0', days: 30, states: ['OUT_OF_MEMORY'] }),
    '/edu/explain?cluster=hpc0&state=OUT_OF_MEMORY&days=30')
  assert.equal(personLink('kim', { role: 'staff', me: 'olive' }), '/edu/trajectory?user=kim')
  assert.equal(personLink('pat', { role: 'viewer', me: 'pat' }), '/me')
  assert.equal(personLink('kim', { role: 'viewer', me: 'pat' }), null)
  assert.equal(peopleNote(1, 1, 'viewer'), 'and 1 other person')
  assert.equal(peopleNote(2, 17, 'pi'), 'and 17 other people, outside your labs')
  assert.equal(peopleNote(2, 0, 'staff'), null)
})

test("a finding's title reads as a sentence, its acronyms whole", () => {
  assert.equal(findingTitle('gpu_jobs_out_of_memory'), 'GPU jobs out of memory')
  assert.equal(findingTitle('network_issues_and_failures'), 'Network issues and failures')
  assert.equal(findingTitle('Widespread Workstation Pressure'), 'Widespread workstation pressure')
  assert.equal(findingTitle('cloud_cost_optimization'), 'Cloud cost optimization')
  assert.equal(findingTitle(''), '')
  assert.equal(findingTitle(null), '')
  assert.equal(quietCount([{ severity: 'warning' }, { severity: 'notice' }, { severity: 'info' }, {}]), 2)
})

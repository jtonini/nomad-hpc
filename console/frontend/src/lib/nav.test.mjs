// node --test src/lib/nav.test.mjs
// The menu by audience (fix 54): who sees what, and which item is "here".
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { menuFor, places, matchScore, whereAmI, familyOf, placeTracker, trail, stepsOf } from './nav.js'

const titles = (s) => s.map((x) => x.title)
const labels = (s) => places(s).map((p) => p.label)

test('a student sees Me, The clusters and Help only', () => {
  const s = menuFor({ role: 'viewer', me: 'stu01' })
  assert.deepEqual(titles(s), ['Me', 'The clusters', 'Help'])
  assert.ok(!labels(s).some((l) => ['Alerts', 'Actions', 'Labs', 'Job similarity', 'Sites'].includes(l)))
  const jobs = places(s).find((p) => p.label === 'My jobs')
  assert.equal(jobs.to, '/edu/explain?user_name=stu01')
})

test('a PI also sees My lab; an instructor My courses', () => {
  const s = menuFor({ role: 'viewer', me: 'prof1', hasLab: true, hasCourse: true })
  assert.deepEqual(titles(s), ['Me', 'My lab', 'My courses', 'The clusters', 'Help'])
})

test('staff see the clusters and admin work; admins also Sites and Actions', () => {
  const op = menuFor({ role: 'operator', me: 'op', hasLab: true, hasCourse: true })
  assert.deepEqual(titles(op), ['Me', 'The clusters', 'Admin', 'Help'])
  assert.ok(labels(op).includes('Courses') && !labels(op).includes('Actions') && !labels(op).includes('Sites'))
  const adm = menuFor({ role: 'admin', me: 'adm', hasCloud: true })
  assert.deepEqual(titles(adm), ['Me', 'The clusters', 'Admin', 'Cloud', 'Help'])
  assert.ok(labels(adm).includes('Actions') && labels(adm).includes('Sites'))
})

test('the item naming the most of the address is the one you are at', () => {
  assert.equal(matchScore('/lab?tab=storage', '/lab', '?tab=storage'), 1)
  assert.equal(matchScore('/lab?tab=storage', '/lab', '?tab=members'), -1)
  assert.equal(matchScore('/diagnostics', '/diagnostics', '?tab=labs'), 0)
  const adm = menuFor({ role: 'admin', me: 'adm' })
  assert.equal(whereAmI(adm, '/diagnostics', '?tab=labs&lab=x').label, 'Labs and groups')
  assert.equal(whereAmI(adm, '/diagnostics', '?tab=storage').page, 'Diagnostics')
  assert.equal(whereAmI(adm, '/edu/explain', '?job=1').label, 'Jobs')
  assert.equal(whereAmI(adm, '/edu/explain', '?user_name=adm').label, 'My jobs')
})

test("a student's pages reached by a link still have a place", () => {
  const s = menuFor({ role: 'viewer', me: 'stu01' })
  assert.equal(whereAmI(s, '/edu/explain', '?job=5').label, 'My jobs')
  assert.equal(whereAmI(s, '/edu/trajectory', '?user=stu01').label, "How I'm doing")
  assert.equal(whereAmI(s, '/edu/recommendations', '').label, "How I'm doing")
  assert.equal(whereAmI(s, '/nowhere', ''), null)
  const pi = menuFor({ role: 'viewer', me: 'prof1', hasLab: true })
  assert.equal(whereAmI(pi, '/lab', '').label, 'Members')
  assert.equal(whereAmI(pi, '/edu/trajectory', '?user=stu01').label, 'Members')
  assert.equal(whereAmI(pi, '/edu/trajectory', '?user=stu01').page, "How they're doing")
  assert.equal(whereAmI(pi, '/edu/trajectory', '?user=prof1').label, "How I'm doing")
})


// fix 57's counts, plus Policy watch for staff (fix 72) and Submit a job for everyone (fix 75)
test('fewer entries: a student 8, a PI 13, staff 21 and 23 (fix 57, 72, 75, 83, 94, 99; Reference, fix 121; Submit, fix 122; Alerts and trends, fix 128; Policies, fix 129; Ask, fix 134; Licenses, fix 137)', () => {
  const shown = (s) => s.reduce((n, x) => n + x.items.filter((i) => !i.hidden).length, 0)
  assert.equal(shown(menuFor({ role: 'viewer', me: 's' })), 8)
  // Submit a job where nomad.toml opens it to everyone (fix 122)
  assert.equal(shown(menuFor({ role: 'viewer', me: 's', submit: true })), 9)
  // a PI: My lab's Cluster use (fix 83)
  const pi = menuFor({ role: 'viewer', me: 'p', hasLab: true })
  assert.equal(shown(pi), 13)
  assert.equal(whereAmI(pi, '/lab', '?tab=clusters').label, 'Cluster use')
  assert.equal(shown(menuFor({ role: 'operator', me: 'o', hasCourse: true })), 21)
  // an admin: Sites is a page of Checks (fix 94), no longer an entry of its own; Corridor display (fix 99)
  assert.equal(shown(menuFor({ role: 'admin', me: 'a', hasCourse: true })), 23)
  assert.equal(whereAmI(menuFor({ role: 'operator', me: 'o' }), '/licenses', '').label, 'Licenses')
  // Settings and Report a problem: under the name, still found by search
  const s = menuFor({ role: 'viewer', me: 's' })
  assert.ok(labels(s).includes('Settings') && labels(s).includes('Report a problem'))
  assert.equal(whereAmI(s, '/settings', '').section, 'Help')
})

test("a family's pages are tabs, the open one marked", () => {
  const s = menuFor({ role: 'viewer', me: 'stu01' })
  // How I'm doing is one page since fix 121: its old tabs' addresses are its own, without tabs
  const here = whereAmI(s, '/edu/recommendations', '?user=stu01')
  assert.equal(here.label, "How I'm doing")
  assert.equal(here.page, null)
  assert.deepEqual(familyOf(here, '/edu/recommendations', '?user=stu01'), [])
  const pi = menuFor({ role: 'viewer', me: 'prof1', hasLab: true })
  const member = whereAmI(pi, '/edu/trajectory', '?user=stu01')
  assert.deepEqual(familyOf(member, '/edu/trajectory', '?user=stu01').map((p) => [p.label, p.current]),
    [['Members', false], ["How they're doing", true]])
  assert.deepEqual(familyOf(whereAmI(s, '/home', ''), '/home', ''), [])
  const adm = menuFor({ role: 'admin', me: 'a' })
  assert.deepEqual(familyOf(whereAmI(adm, '/groups', ''), '/groups', '').map((p) => p.label),
    ['Labs', 'Groups', 'Term reports'])
  assert.equal(whereAmI(adm, '/infrastructure', '').label, 'Overview')
  // staff: their own pages found, under Me, not shown in the menu
  const me = whereAmI(adm, '/me', '')
  assert.equal(me.section, 'Me') && assert.equal(me.hidden, true)
})

test('you stay in the family you came by while the page picks whom it shows (fix 57)', () => {
  const pi = menuFor({ role: 'viewer', me: 'prof1', hasLab: true })
  const t = placeTracker()
  // Members, then its Over time tab; the page opens prof1's own record
  t.followed('Members', '/edu/trajectory', 0)
  assert.equal(t.here(pi, '/edu/trajectory', '', 1).label, 'Members')
  const own = t.here(pi, '/edu/trajectory', '?user=prof1', 2)
  assert.equal(own.label, 'Members')
  assert.deepEqual(familyOf(own, '/edu/trajectory', '?user=prof1').map((p) => p.current), [false, true])
  // ... and How I'm doing's own Over time is How I'm doing's
  t.followed("How I'm doing", '/edu/trajectory?user=prof1', 3)
  assert.equal(t.here(pi, '/edu/trajectory', '?user=prof1', 4).label, "How I'm doing")
  // staff on People, opening their own record: still People
  const adm = menuFor({ role: 'admin', me: 'adm' })
  const s = placeTracker()
  assert.equal(s.here(adm, '/edu/trajectory', '', 0).label, 'People')
  assert.equal(s.here(adm, '/edu/trajectory', '?user=adm', 1).label, 'People')
  assert.equal(s.here(adm, '/edu/explain', '', 2).label, 'Jobs')
  assert.equal(s.here(adm, '/edu/explain', '?user_name=adm', 3).label, 'Jobs')
  // another ?tab, or another page, is placed afresh (Back to the labs: Labs and groups)
  assert.equal(s.here(adm, '/diagnostics', '?tab=network', 4).label, 'Checks')
  assert.equal(s.here(adm, '/diagnostics', '?tab=labs', 5).label, 'Labs and groups')
  assert.equal(s.here(adm, '/diagnostics', '?tab=storage', 6).label, 'Checks')
  // a link followed long ago doesn't count
  s.followed('People', '/edu/trajectory', 0)
  assert.equal(s.here(adm, '/edu/trajectory', '?user=adm', 60_000).label, 'How I\'m doing')
})

test("a family's first page is named, and one page is always marked (fix 57)", () => {
  const adm = menuFor({ role: 'admin', me: 'a', hasCloud: true })
  assert.equal(whereAmI(adm, '/edu/trajectory', '').page, 'Over time')
  assert.equal(whereAmI(adm, '/readiness', '').page, 'Data readiness')
  assert.equal(whereAmI(adm, '/cloud', '').page, 'Monitoring')
  assert.equal(whereAmI(adm, '/dashboard', '').page, null)          // Overview's is Overview
  const stu = menuFor({ role: 'viewer', me: 'bob' })
  const bare = whereAmI(stu, '/edu/trajectory', '')
  assert.equal(bare.label, "How I'm doing")
  assert.deepEqual(familyOf(bare, '/edu/trajectory', ''), [])
})

test('Sites is a page of Checks, for admins only (fix 94)', () => {
  const adm = menuFor({ role: 'admin', me: 'adm' })
  const clusters = adm.find((s) => s.title === 'The clusters')
  assert.ok(!clusters.items.some((i) => i.label === 'Sites'))
  const here = whereAmI(adm, '/sites', '')
  assert.equal(here.label, 'Checks')
  assert.equal(here.page, 'Sites')
  assert.deepEqual(familyOf(here, '/sites', '').map((p) => [p.label, p.current]),
    [['Data readiness', false], ['Diagnostics', false], ['Sites', true]])
  // found by what it is about
  const sites = places(adm).find((p) => p.label === 'Sites')
  assert.equal(sites.section, 'Admin')
  assert.ok(sites.words.includes('sync') && sites.words.includes('maintenance'))
  const op = menuFor({ role: 'operator', me: 'op' })
  const checks = places(op).find((p) => p.label === 'Checks')
  assert.deepEqual(checks.pages.map((p) => p.label), ['Data readiness', 'Diagnostics'])
  assert.equal(whereAmI(op, '/sites', ''), null)
})

test('Corridor display: admins only, under Admin (fix 99)', () => {
  const adm = menuFor({ role: 'admin', me: 'a' })
  const admin = adm.find((s) => s.title === 'Admin')
  assert.ok(admin.items.some((i) => i.label === 'Corridor display' && i.to === '/corridor'))
  assert.ok(!labels(menuFor({ role: 'operator', me: 'o' })).includes('Corridor display'))
  assert.ok(!labels(menuFor({ role: 'viewer', me: 'v' })).includes('Corridor display'))
})

// Fix 117: the trail in the header is links, and goes as deep as the address.
const at = (s, path, search = '', stay = null) => trail(s, whereAmI(s, path, search, stay), path, search)
const words = (t) => t.map((x) => (x.to ? `${x.label}=${x.to}` : x.label)).join(' › ')

test('the trail links each part to its page, all but where you are', () => {
  const stu = menuFor({ role: 'viewer', me: 'kim' })
  assert.equal(words(at(stu, '/nodes')), 'The clusters=/dashboard › Nodes')
  // The section's first page, when it is where you are, isn't a link.
  assert.equal(words(at(stu, '/home')), 'Me › Home')
  assert.equal(words(at(stu, '/dashboard')), 'The clusters › Overview')
  // One page for a student (fix 122); staff keep Systems and busy times
  assert.equal(words(at(stu, '/infrastructure')), 'The clusters=/dashboard › Overview')
  assert.equal(words(at(menuFor({ role: 'operator', me: 'op' }), '/infrastructure')),
    'The clusters=/dashboard › Overview=/dashboard › Systems and busy times')
  const adm = menuFor({ role: 'admin', me: 'adm', hasCloud: true })
  // A name said once.
  assert.equal(words(at(adm, '/cloud/forecast')), 'Cloud=/cloud › Forecast')
  assert.equal(words(at(adm, '/edu/recommendations', '', 'People')),
    'Admin=/alerts › People=/edu/trajectory › Recommendations')
})

test('what the address opens is a step of its own: a cluster, a node, a person, a job', () => {
  const stu = menuFor({ role: 'viewer', me: 'kim' })
  assert.equal(words(at(stu, '/nodes', '?cluster=hpc1&node=cn01')),
    'The clusters=/dashboard › Nodes=/nodes › hpc1=/nodes?cluster=hpc1 › cn01')
  // A sort or a filter is kept on the way back; not a step.
  assert.equal(words(at(stu, '/nodes', '?only=gpu&cluster=hpc1')),
    'The clusters=/dashboard › Nodes=/nodes › hpc1')
  assert.deepEqual(stepsOf('/nodes', '?only=gpu&cluster=hpc1&node=cn01').map((x) => x.to),
    ['/nodes?only=gpu&cluster=hpc1', '/nodes?only=gpu&cluster=hpc1&node=cn01'])
  // Your own jobs: ?user_name=you is the page; a job is the step.
  assert.equal(words(at(stu, '/edu/explain', '?user_name=kim&job=123&site=hpc1')),
    'Me=/home › My jobs=/edu/explain?user_name=kim › Job 123')
  const adm = menuFor({ role: 'admin', me: 'adm' })
  assert.equal(words(at(adm, '/edu/explain', '?user_name=pat&state=FAILED&job=9&site=hpc0')),
    'Admin=/alerts › Jobs=/edu/explain › pat=/edu/explain?user_name=pat&state=FAILED › Job 9')
  assert.equal(words(at(adm, '/edu/trajectory', '?user=pat', 'People')),
    'Admin=/alerts › People=/edu/trajectory › Over time=/edu/trajectory › pat')
  // Your own record: the page itself, no step.
  assert.equal(at(stu, '/edu/trajectory', '?user=kim').at(-1).label, "How I'm doing")
  // A PI's lab member, from Members.
  const pi = menuFor({ role: 'viewer', me: 'olive', hasLab: true })
  assert.equal(words(at(pi, '/edu/trajectory', '?user=pat', 'Members')),
    "My lab=/lab?tab=members › Members=/lab?tab=members › How they're doing=/edu/trajectory › pat")
  assert.equal(words(at(pi, '/lab', '?tab=storage&server=fs1&path=%2Fhome%2Flab')),
    'My lab=/lab?tab=members › Storage=/lab?tab=storage › fs1=/lab?tab=storage&server=fs1 › /home/lab')
  // Staff: a lab from Labs; a Diagnostics section and a node in it.
  assert.equal(words(at(adm, '/diagnostics', '?tab=labs&lab=biochem')),
    'Admin=/alerts › Labs and groups=/diagnostics?tab=labs › Labs=/diagnostics?tab=labs › biochem')
  assert.equal(words(at(adm, '/diagnostics', '?tab=nodes&node=node01&cluster=hpc0')),
    'Admin=/alerts › Checks=/readiness › Diagnostics=/diagnostics › Nodes=/diagnostics?tab=nodes › node01')
  assert.equal(words(at(adm, '/diagnostics', '?tab=bogus')),
    'Admin=/alerts › Checks=/readiness › Diagnostics')
})

test('a page the menu does not list sits under the one it is reached from', () => {
  const stu = menuFor({ role: 'viewer', me: 'kim' })
  const here = whereAmI(stu, '/nodes/timeline', '?site=hpc1&node=cn01')
  assert.equal(here.label, 'Nodes')
  assert.equal(here.under, 'Timeline')
  assert.deepEqual(familyOf(here, '/nodes/timeline', '?site=hpc1&node=cn01'), [])
  assert.equal(words(at(stu, '/nodes/timeline', '?site=hpc1&node=cn01&from=x')),
    'The clusters=/dashboard › Nodes=/nodes › hpc1=/nodes?cluster=hpc1 › ' +
    'cn01=/nodes?cluster=hpc1&node=cn01 › Timeline')
  const adm = menuFor({ role: 'admin', me: 'adm' })
  assert.equal(words(at(adm, '/clusters')), 'Admin=/alerts › Checks=/readiness › Sites=/sites › Cluster management')
  assert.deepEqual(familyOf(whereAmI(adm, '/clusters', ''), '/clusters', ''), [])
  // An operator has no Sites: no trail rather than a wrong one.
  assert.equal(whereAmI(menuFor({ role: 'operator', me: 'op' }), '/clusters', ''), null)
  assert.equal(whereAmI(stu, '/nowhere', ''), null)
  assert.deepEqual(trail(stu, null, '/nowhere', ''), [])
})

// Fix 121: Guide is for everyone; the reference only for staff.
test('Guide opens the guide for everyone; Reference is staff only', () => {
  const items = (m) => m.find((x) => x.title === 'Help').items.filter((i) => !i.hidden).map((i) => `${i.label}=${i.to}`)
  const ask = 'Ask Research Computing=/help'                    // fix 134: the site's name, when it gives one
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'kim' })), ['Guide=/guide', ask])
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'olive', hasLab: true })), ['Guide=/guide', ask])
  assert.deepEqual(items(menuFor({ role: 'operator', me: 'op' })), ['Guide=/guide', ask, 'Reference=/reference',
    'Policies=/policies'])
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'kim', team: 'Helpdesk' })), ['Guide=/guide', 'Ask Helpdesk=/help'])
  const s = menuFor({ role: 'viewer', me: 'kim' })
  assert.equal(whereAmI(s, '/guide', '').label, 'Guide')
})

// Fix 129: Policies for everyone once nomad.toml lists one; staff always.
test('Policies: for everyone once there is one, staff always', () => {
  const items = (m) => m.find((x) => x.title === 'Help').items.filter((i) => !i.hidden).map((i) => i.label)
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'kim', policies: 2 })), ['Guide', 'Ask Research Computing', 'Policies'])
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'kim', policies: 0 })), ['Guide', 'Ask Research Computing'])
  assert.ok(items(menuFor({ role: 'admin', me: 'a', policies: 0 })).includes('Policies'))
  const s = menuFor({ role: 'viewer', me: 'kim', policies: 1 })
  assert.equal(whereAmI(s, '/policies', '?open=usage-policy').label, 'Policies')
})

// Fix 123: a lab without workstations (or storage) has no such page.
test('a lab with no workstations or storage has no such entries', () => {
  const items = (m) => m.find((x) => x.title === 'My lab').items.filter((i) => !i.hidden).map((i) => i.label)
  const all = items(menuFor({ role: 'viewer', me: 'p', hasLab: true }))
  assert.ok(all.includes('Workstations') && all.includes('Storage'))
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'p', hasLab: true, labWorkstations: 0, labStorage: 2 })),
    ['Members', "The lab's jobs", 'Cluster use', 'Storage'])
  assert.deepEqual(items(menuFor({ role: 'viewer', me: 'p', hasLab: true, labWorkstations: 0, labStorage: 0 })),
    ['Members', "The lab's jobs", 'Cluster use'])
})

// Fix 126: the report emailed to a PI each term, on My lab for the PI (not a
// research assistant), and every lab's under Labs and groups for staff.
test("a PI's term report is on My lab; staff's term reports under Labs and groups", () => {
  const items = (m) => m.find((x) => x.title === 'My lab').items.filter((i) => !i.hidden).map((i) => i.label)
  const pi = menuFor({ role: 'viewer', me: 'kim', hasLab: true, leadsLab: true })
  assert.ok(items(pi).includes('Term report'))
  assert.equal(whereAmI(pi, '/lab/report', '').label, 'Term report')
  const ra = menuFor({ role: 'viewer', me: 'pat', hasLab: true, leadsLab: false })
  assert.ok(!items(ra).includes('Term report'))
  const adm = menuFor({ role: 'admin', me: 'a' })
  const here = whereAmI(adm, '/lab/report', '?lab=kim%24')
  assert.equal(here.label, 'Labs and groups')
  assert.equal(familyOf(here, '/lab/report', '?lab=kim%24').find((p) => p.current).label, 'Term reports')
})

// Fix 128: Alerts and Trends and signals, one entry: Now, Trends, Dynamics.
test('alerts and trends are one entry with three pages', () => {
  const adm = menuFor({ role: 'admin', me: 'a' })
  assert.ok(!labels(adm).includes('Trends and signals') && labels(adm).includes('Alerts and trends'))
  for (const [to, page] of [['/alerts', 'Now'], ['/insights', 'Trends'], ['/dynamics', 'Dynamics']]) {
    const here = whereAmI(adm, to, '')
    assert.equal(here.label, 'Alerts and trends')
    assert.equal(familyOf(here, to, '').find((p) => p.current).label, page)
  }
  assert.deepEqual(familyOf(whereAmI(adm, '/insights', ''), '/insights', '').map((p) => p.label), ['Now', 'Trends', 'Dynamics'])
})

test('fix 135: My files, under Me, only where a cluster lets files be moved and it is open to them', () => {
  const shownLabels = (s) => s.flatMap((x) => x.items.filter((i) => !i.hidden).map((i) => i.label))
  assert.ok(!shownLabels(menuFor({ role: 'viewer', me: 's' })).includes('My files'))
  const s = menuFor({ role: 'viewer', me: 's', submit: true, files: true })
  const me = s.find((x) => x.title === 'Me').items.filter((i) => !i.hidden).map((i) => i.label)
  assert.deepEqual(me.slice(0, 4), ['Home', 'My jobs', 'Submit a job', 'My files'])
  assert.equal(whereAmI(s, '/files', '?site=c1&dir=/home/s').label, 'My files')
  assert.ok(shownLabels(menuFor({ role: 'operator', me: 'o', files: true })).includes('My files'))
})

test('My accounts: where people ask for their own, or theirs is asked for (1.76.0); never for staff', () => {
  const item = (ctx) => menuFor(ctx)[0].items.find((i) => i.to === '/accounts')
  assert.equal(item({ role: 'viewer', me: 'bo', accounts: true }).hidden, false)
  assert.equal(item({ role: 'viewer', me: 'bo' }).hidden, true)
  assert.equal(item({ role: 'admin', me: 'adam', accounts: true }).hidden, true)
})

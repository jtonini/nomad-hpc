import { Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { Sidebar } from '@/components/layout/Sidebar'
import { Header, ViewAsBanner } from '@/components/layout/Header'
import { PageFamily } from '@/components/layout/PageFamily'
import { Suspense, useState, useEffect } from 'react'
import { LoginPage } from '@/pages/LoginPage'
import { WelcomePage } from '@/pages/WelcomePage'
import { StaffOnly, AdminOnly } from '@/components/common/Restricted'
import { ConfigBanner } from '@/components/common/ConfigBanner'
import { MaintenanceBanner } from '@/components/Maintenance'
import { currentUser, isStaff } from '@/lib/session'
import { PageBoundary, page } from '@/components/common/PageBoundary'
import { forgetAnswers } from '@/hooks/useApi'
import { IdleWarning } from '@/components/layout/IdleWarning'
import { noteSession } from '@/lib/sessionKeeper'
import { askSite } from '@/hooks/siteSettings'
import { startKnown, startPath } from '@/lib/startPage'

// Each page's code is fetched the first time it is opened, so signing in
// downloads the menu and the first page rather than every page and chart.
const DashboardPage = page(() => import('@/pages/DashboardPage'), 'DashboardPage')
// Admin > Shell (nomad 1.69.0): its own chunk, with the terminal (xterm.js) in it.
const ShellPage = page(() => import('@/pages/ShellPage'), 'ShellPage')
const HomePage = page(() => import('@/pages/HomePage'), 'HomePage')
const SubmitPage = page(() => import('@/pages/SubmitPage'), 'SubmitPage')
const MyStoragePage = page(() => import('@/pages/MyStoragePage'), 'MyStoragePage')
const MyAccountsPage = page(() => import('@/pages/MyAccountsPage'), 'MyAccountsPage')
const MyActivityPage = page(() => import('@/pages/MyActivityPage'), 'MyActivityPage')
const LabReportPage = page(() => import('@/pages/LabReportPage'), 'LabReportPage')
const ReadinessPage = page(() => import('@/pages/ReadinessPage'), 'ReadinessPage')
const DiagnosticsPage = page(() => import('@/pages/DiagnosticsPage'), 'DiagnosticsPage')
const PredictPage = page(() => import('@/pages/PredictPage'), 'PredictPage')
const EduExplainPage = page(() => import('@/pages/EduExplainPage'), 'EduExplainPage')
const EduTrajectoryPage = page(() => import('@/pages/EduTrajectoryPage'), 'EduTrajectoryPage')
const EduReportsPage = page(() => import('@/pages/EduReportsPage'), 'EduReportsPage')
const RecommendationsPage = page(() => import('@/pages/RecommendationsPage'), 'RecommendationsPage')
const AlertsPage = page(() => import('@/pages/AlertsPage'), 'AlertsPage')
const PolicyWatchPage = page(() => import('@/pages/PolicyWatchPage'), 'PolicyWatchPage')
const InteractiveSessionsPage = page(() => import('@/pages/InteractiveSessionsPage'), 'InteractiveSessionsPage')
const LicensesPage = page(() => import('@/pages/LicensesPage'), 'LicensesPage')
const InfrastructurePage = page(() => import('@/pages/InfrastructurePage'), 'InfrastructurePage')
const GroupsPage = page(() => import('@/pages/GroupsPage'), 'GroupsPage')
const NodesPage = page(() => import('@/pages/NodesPage'), 'NodesPage')
const SettingsPage = page(() => import('@/pages/SettingsPage'), 'SettingsPage')
const NetworkPage = page(() => import('@/pages/NetworkPage'), 'NetworkPage')
const CloudPage = page(() => import('@/pages/CloudPage'), 'CloudPage')
const ClustersPage = page(() => import('@/pages/ClustersPage'), 'ClustersPage')
const SitesPage = page(() => import('@/pages/SitesPage'), 'SitesPage')
const ActionsPage = page(() => import('@/pages/ActionsPage'), 'ActionsPage')
const CorridorPage = page(() => import('@/pages/CorridorPage'), 'CorridorPage')
const NodeTimelinePage = page(() => import('@/pages/NodeTimelinePage'), 'NodeTimelinePage')
const CoursesPage = page(() => import('@/pages/CoursesPage'), 'CoursesPage')
const CloudAnalyticsPage = page(() => import('@/pages/CloudAnalyticsPage'), 'CloudAnalyticsPage')
const CloudForecastPage = page(() => import('@/pages/CloudForecastPage'), 'CloudForecastPage')
const ActivityPage = page(() => import('@/pages/ActivityPage'), 'ActivityPage')
const IssuePage = page(() => import('@/pages/IssuePage'), 'IssuePage')
// Ask for help (fix 134): a request to the computing center, numbered, with the person's own context.
const HelpPage = page(() => import('@/pages/HelpPage'), 'HelpPage')
const FilesPage = page(() => import('@/pages/FilesPage'), 'FilesPage')
const InsightsPage = page(() => import('@/pages/InsightsPage'))
const ReferencePage = page(() => import('@/pages/ReferencePage'))
// Help > Guide (fix 121): for everyone; the reference stays for staff.
const GuidePage = page(() => import('@/pages/GuidePage'), 'GuidePage')
const PoliciesPage = page(() => import('@/pages/PoliciesPage'), 'PoliciesPage')
const DynamicsPage = page(() => import('@/pages/DynamicsPage'))

// Back from campus sign-in (/sso-complete#code=...): the login page finishes
// it, whatever session this browser had before.
const SSO_RETURN = window.location.pathname === '/sso-complete'

export default function App() {
  const [user, setUser] = useState(null)
  const [checking, setChecking] = useState(!SSO_RETURN)

  // Ask the server who this session belongs to, rather than trusting what was
  // stored at login: roles change, and accounts are deleted. A 401 is handled
  // by the fetch wrapper in main.jsx (clears the session, back to login). If
  // the server cannot be reached, fall back to the last confirmed identity so
  // a restart does not throw everyone out.
  useEffect(() => {
    if (SSO_RETURN) return
    if (!localStorage.getItem('nomad_token')) {
      setChecking(false)
      return
    }
    fetch('/api/auth/me')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.user?.username) {
          noteSession(d.session)
          const confirmed = { username: d.user.username, role: d.user.role }
          // Viewing as someone (fix 57): by whom, and until when (kept from the start).
          if (d.user.view_as_by) {
            Object.assign(confirmed, { view_as_by: d.user.view_as_by, read_only: true,
                                       view_as_until: currentUser()?.view_as_until,
                                       ...(d.user.as_pi ? { as_pi: true } : {}) })
          } else if (d.user.pi_view) {
            // Their own PI view (fix 67): until their session ends.
            Object.assign(confirmed, { pi_view: true, view_as_until: currentUser()?.view_as_until })
          } else if (d.user.role_view) {
            // Seeing it as a lower role (fix 119): until their session ends.
            Object.assign(confirmed, { role_view: d.user.role_view, view_as_until: currentUser()?.view_as_until })
          }
          localStorage.setItem('nomad_user', JSON.stringify(confirmed))
          setUser(confirmed)
        } else {
          setUser(currentUser())
        }
      })
      .catch(() => setUser(currentUser()))
      .finally(() => setChecking(false))
  }, [])

  const handleLogout = () => {
    forgetAnswers()
    localStorage.removeItem('nomad_token')
    localStorage.removeItem('nomad_user')
    setUser(null)
  }

  // An invitation's link (fix 151): setting one's own password, before any account exists.
  if (window.location.pathname === '/welcome') return <WelcomePage />
  if (checking) return null
  if (!user) return <LoginPage onLogin={setUser} />
  return <Shell user={user} />
}

// On a phone the menu slides over the page from a button in the header and
// closes on every page change; from md (768 px) up it stays beside the page.
// The Console's own address (/): Home for everyone but staff; staff where the
// site says ([console] staff_start, nomad 1.68.4), asked of /api/branding first.
function StartPage({ user }) {
  const staff = isStaff(user)
  const [known, setKnown] = useState(!staff || startKnown())
  useEffect(() => {
    if (!known) askSite().then(() => setKnown(true))
  }, [known])
  if (!known) return null                    // a moment, while the site's settings come
  return <Navigate to={startPath(staff)} replace />
}

function Shell({ user }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const location = useLocation()
  useEffect(() => { setMenuOpen(false) }, [location.pathname, location.search])

  return (
    <div className="flex h-screen supports-[height:100dvh]:h-dvh overflow-hidden bg-background text-foreground">
      <Sidebar open={menuOpen} onClose={() => setMenuOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <ViewAsBanner />
        <IdleWarning />
        <Header onMenu={() => setMenuOpen(true)} />
        <ConfigBanner />
        {/* What is in maintenance, and what is coming (fix 93). */}
        <MaintenanceBanner />
        <main className="min-w-0 flex-1 overflow-y-auto px-3 py-4 sm:px-6 sm:py-6">
          <PageFamily />
          <PageBoundary key={location.pathname}>
          <Suspense fallback={<PageLoading />}>
          <Routes>
            {/* Researchers land on their own work; staff on the cluster. */}
            <Route path="/" element={<StartPage user={user} />} />
            <Route path="/sso-complete" element={<Navigate to="/" replace />} />
            {/* Your jobs now and lately, and what is worth a look (fix 54). */}
            <Route path="/home" element={<HomePage />} />
            <Route path="/submit" element={<SubmitPage />} />
            <Route path="/files" element={<FilesPage />} />
            <Route path="/me" element={<MyActivityPage />} />
            <Route path="/storage" element={<MyStoragePage />} />
            <Route path="/accounts" element={<MyAccountsPage />} />
            {/* A PI's lab; the page and the API both check they lead one. */}
            <Route path="/lab" element={<DiagnosticsPage lab />} />
            {/* Each lab's term report (fix 126): a PI's own labs', staff any lab's; the API decides. */}
            <Route path="/lab/report" element={<LabReportPage />} />
            {/* Courses a person teaches (or, for staff, any): the API decides what each may see */}
            <Route path="/courses" element={<CoursesPage />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/infrastructure" element={<InfrastructurePage />} />
            <Route path="/nodes" element={<NodesPage />} />
            {/* One node over a window (fix 101): anyone signed in; their own jobs (staff: everyone's). */}
            <Route path="/nodes/timeline" element={<NodeTimelinePage />} />
            <Route path="/edu/explain" element={<EduExplainPage />} />
            <Route path="/edu/trajectory" element={<EduTrajectoryPage />} />
            <Route path="/edu/recommendations" element={<RecommendationsPage />} />
            <Route path="/reference" element={<ReferencePage />} />
            <Route path="/guide" element={<GuidePage />} />
            <Route path="/policies" element={<PoliciesPage />} />
            <Route path="/issue" element={<IssuePage />} />
            <Route path="/help" element={<HelpPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            {/* The whole installation: operators and admins. The API enforces
                this too; the guard only saves a viewer a page of refusals. */}
            <Route path="/readiness" element={<StaffOnly><ReadinessPage /></StaffOnly>} />
            <Route path="/diagnostics" element={<StaffOnly><DiagnosticsPage /></StaffOnly>} />
            <Route path="/predict" element={<StaffOnly><PredictPage /></StaffOnly>} />
            <Route path="/edu/reports" element={<StaffOnly><EduReportsPage /></StaffOnly>} />
            <Route path="/interactive" element={<StaffOnly><InteractiveSessionsPage /></StaffOnly>} />
            <Route path="/licenses" element={<StaffOnly><LicensesPage /></StaffOnly>} />
            <Route path="/groups" element={<StaffOnly><GroupsPage /></StaffOnly>} />
            <Route path="/alerts" element={<StaffOnly><AlertsPage /></StaffOnly>} />
            <Route path="/watch" element={<StaffOnly><PolicyWatchPage /></StaffOnly>} />
            <Route path="/network" element={<StaffOnly><NetworkPage /></StaffOnly>} />
            <Route path="/cloud" element={<StaffOnly><CloudPage /></StaffOnly>} />
            <Route path="/cloud/analytics" element={<StaffOnly><CloudAnalyticsPage /></StaffOnly>} />
            <Route path="/cloud/forecast" element={<StaffOnly><CloudForecastPage /></StaffOnly>} />
            <Route path="/insights" element={<StaffOnly><InsightsPage /></StaffOnly>} />
            <Route path="/dynamics" element={<StaffOnly><DynamicsPage /></StaffOnly>} />
            <Route path="/activity" element={<StaffOnly><ActivityPage /></StaffOnly>} />
            {/* Changes how the Console reaches the clusters: admins only. */}
            <Route path="/clusters" element={<AdminOnly><ClustersPage /></AdminOnly>} />
            <Route path="/sites" element={<AdminOnly><SitesPage /></AdminOnly>} />
            {/* Starts nomad commands on the hub and the sites: admins only. */}
            <Route path="/actions" element={<AdminOnly><ActionsPage /></AdminOnly>} />
            {/* The corridor display (fix 99): its preview and how it is set up; the screen itself is /display. */}
            <Route path="/corridor" element={<AdminOnly><CorridorPage /></AdminOnly>} />
            {/* A terminal on a machine as its admin account (nomad 1.69.0): admins, where [console.shell] turns it on. */}
            <Route path="/shell" element={<AdminOnly><ShellPage /></AdminOnly>} />
            {/* Any other address (an old link, or the one a page for visitors off
                the campus network was served at, reloaded once on the VPN):
                one's start page, not an empty one (fix 155). */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          </Suspense>
          </PageBoundary>
        </main>
      </div>
    </div>
  )
}

// Shown while a page's code arrives (usually well under a second); after a
// moment, so a quick load doesn't flash it.
function PageLoading() {
  const [show, setShow] = useState(false)
  useEffect(() => {
    const t = setTimeout(() => setShow(true), 300)
    return () => clearTimeout(t)
  }, [])
  if (!show) return null
  return (
    <div role="status" className="flex items-center gap-2 py-8 text-sm text-muted-foreground">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground" />
      Loading…
    </div>
  )
}

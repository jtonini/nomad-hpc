import { Outlet, useLocation } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { Header } from './Header'

// Pages read best at a width the eye can follow (the Console's page rules):
// on a wide screen a row's first and last columns are within one glance.
// A few pages are pictures that use the whole screen (the corridor display,
// the shell, the nodes' timeline).
const FULL_WIDTH = ['/corridor', '/shell', '/nodes/timeline']

export function AppLayout() {
  const { pathname } = useLocation()
  const full = FULL_WIDTH.some((p) => pathname === p || pathname.startsWith(`${p}/`))
  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      <div className="flex flex-1 flex-col overflow-hidden">
        <Header />
        <main className="flex-1 overflow-y-auto p-6">
          <div className={full ? 'w-full' : 'mx-auto w-full max-w-[1280px]'}>
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

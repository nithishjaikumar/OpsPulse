import { useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  LayoutDashboard,
  Cpu,
  Activity,
  AlertTriangle,
  GitBranch,
  FlaskConical,
  Server,
  Bell,
  Settings,
  Search,
  Sun,
  Moon,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Radio,
  Menu,
  X,
  WifiOff,
} from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { useSSE } from '@/hooks/useSSE'
import { LiveIndicator } from '@/components/ui'
import { CommandPalette } from '@/components/CommandPalette'
import { cn, formatRelative } from '@/utils/format'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/devices', label: 'Device Fleet', icon: Cpu },
  { to: '/events', label: 'Live Events', icon: Activity },
  { to: '/incidents', label: 'Incidents', icon: AlertTriangle },
  { to: '/rules', label: 'Rules Engine', icon: GitBranch },
  { to: '/chaos', label: 'Chaos Lab', icon: FlaskConical },
  { to: '/health', label: 'System Health', icon: Server },
  { to: '/notifications', label: 'Notifications', icon: Bell },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function AppShell() {
  const operator = useAppStore((s) => s.operator)
  const clearAuth = useAppStore((s) => s.clearAuth)
  const theme = useAppStore((s) => s.theme)
  const toggleTheme = useAppStore((s) => s.toggleTheme)
  const collapsed = useAppStore((s) => s.sidebarCollapsed)
  const toggleSidebar = useAppStore((s) => s.toggleSidebar)
  const streamStatus = useAppStore((s) => s.streamStatus)
  const lastSyncAt = useAppStore((s) => s.lastSyncAt)
  const setCommandOpen = useAppStore((s) => s.setCommandOpen)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()

  useSSE(Boolean(operator))

  const { data: unread } = useQuery({
    queryKey: ['unread'],
    queryFn: () => apiFetch<{ unread: number }>('/api/v1/notifications/unread-count'),
    staleTime: 15_000,
    refetchInterval: streamStatus === 'connected' ? false : 30_000,
  })

  const handleLogout = async () => {
    try {
      await apiFetch('/api/v1/auth/logout', { method: 'POST' })
    } catch {
      // clear locally regardless
    }
    clearAuth()
    navigate('/login')
  }

  const activeLabel =
    NAV_ITEMS.find((n) => (n.end ? location.pathname === n.to : location.pathname.startsWith(n.to)))?.label ||
    'Operations'

  const renderSidebarContent = (isMobile: boolean) => {
    const narrow = !isMobile && collapsed
    return (
      <>
        <div className="flex h-14 items-center justify-between border-b border-line px-3.5 shrink-0">
          <div className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control bg-accent text-white shadow-sm">
              <Radio className="h-4 w-4" />
            </div>
            {!narrow && (
              <div className="leading-tight truncate">
                <div className="text-sm font-semibold tracking-tight text-ink">OpsPulse</div>
                <div className="text-[10px] text-ink-faint">Reliable by design</div>
              </div>
            )}
          </div>
          {isMobile ? (
            <button
              onClick={() => setMobileMenuOpen(false)}
              className="rounded-control p-1 text-ink-faint hover:bg-subtle hover:text-ink"
              aria-label="Close navigation menu"
            >
              <X className="h-4 w-4" />
            </button>
          ) : (
            <button
              onClick={toggleSidebar}
              className="hidden md:inline-flex rounded-control p-1 text-ink-faint hover:bg-subtle hover:text-ink"
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            </button>
          )}
        </div>

        <nav className="flex-1 overflow-y-auto p-2 space-y-0.5" aria-label="Primary navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              title={narrow ? label : undefined}
              onClick={() => isMobile && setMobileMenuOpen(false)}
              className={({ isActive }) =>
                cn(
                  'relative flex items-center gap-2.5 rounded-control px-2.5 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-accent-soft text-accent'
                    : 'text-ink-muted hover:bg-subtle hover:text-ink',
                  narrow && 'justify-center px-0',
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              {!narrow && <span className="truncate">{label}</span>}
              {!narrow && to === '/notifications' && unread && unread.unread > 0 && (
                <span className="ml-auto rounded-full bg-crit px-1.5 py-0.5 text-[10px] font-semibold text-white tabular-nums">
                  {unread.unread > 99 ? '99+' : unread.unread}
                </span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-line p-3 shrink-0">
          {!narrow && operator && (
            <div className="mb-2 px-1 space-y-0.5">
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-xs font-medium text-ink truncate">{operator.full_name}</span>
                <span className="rounded border border-accent/30 bg-accent-soft px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-accent shrink-0">
                  {operator.role}
                </span>
              </div>
              <div className="text-[11px] text-ink-faint truncate">{operator.email}</div>
            </div>
          )}
          <button
            onClick={handleLogout}
            className={cn(
              'flex w-full items-center gap-2 rounded-control px-2.5 py-1.5 text-xs font-medium text-ink-muted hover:bg-crit/10 hover:text-crit transition-colors',
              narrow && 'justify-center px-0',
            )}
          >
            <LogOut className="h-3.5 w-3.5" />
            {!narrow && <span>Sign out</span>}
          </button>
        </div>
      </>
    )
  }

  return (
    <div className="flex h-full bg-canvas text-ink">
      {/* Desktop sidebar */}
      <aside
        className={cn(
          'hidden md:flex flex-col border-r border-line bg-surface transition-all duration-150 shrink-0',
          collapsed ? 'w-16' : 'w-60',
        )}
      >
        {renderSidebarContent(false)}
      </aside>

      {/* Mobile drawer sidebar */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-50 flex md:hidden bg-black/60 backdrop-blur-[1px]"
          onClick={() => setMobileMenuOpen(false)}
        >
          <aside
            className="flex w-64 max-w-[82vw] flex-col border-r border-line bg-surface shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {renderSidebarContent(true)}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div className="flex flex-1 flex-col min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-line bg-surface px-3 sm:px-4 md:px-6">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="md:hidden rounded-control border border-line bg-elevated p-1.5 text-ink-muted hover:bg-subtle hover:text-ink"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <h1 className="text-sm font-semibold text-ink truncate">{activeLabel}</h1>
            {lastSyncAt && (
              <span className="hidden lg:inline text-[11px] text-ink-faint">
                Synced {formatRelative(lastSyncAt)}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => setCommandOpen(true)}
              className="hidden sm:flex items-center gap-2 rounded-control border border-line bg-elevated px-2.5 py-1.5 text-xs text-ink-faint hover:border-line-strong hover:text-ink transition-colors"
              aria-label="Open global search"
            >
              <Search className="h-3.5 w-3.5" />
              <span>Search...</span>
              <kbd className="ml-2 rounded border border-line bg-surface px-1 py-0.5 text-[10px]">
                Ctrl+K
              </kbd>
            </button>

            <LiveIndicator status={streamStatus} />

            <button
              onClick={() => navigate('/notifications')}
              className="relative rounded-control border border-line bg-elevated p-1.5 text-ink-muted hover:bg-subtle hover:text-ink"
              aria-label="Open notifications"
            >
              <Bell className="h-4 w-4" />
              {unread && unread.unread > 0 && (
                <span className="absolute -top-1 -right-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-crit px-1 text-[9px] font-bold text-white tabular-nums">
                  {unread.unread > 99 ? '99+' : unread.unread}
                </span>
              )}
            </button>

            <button
              onClick={toggleTheme}
              className="rounded-control border border-line bg-elevated p-1.5 text-ink-muted hover:bg-subtle hover:text-ink"
              aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
            >
              {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        {/* Non-blocking stale/reconnecting banner preserving previously loaded data */}
        {(streamStatus === 'reconnecting' || streamStatus === 'offline') && (
          <div
            role="status"
            className="flex items-center gap-2 border-b border-warn/30 bg-warn/10 px-4 py-1.5 text-xs text-warn"
          >
            <WifiOff className="h-3.5 w-3.5 shrink-0" />
            <span>
              Live stream {streamStatus === 'reconnecting' ? 'reconnecting' : 'offline'} — showing last synced data
              {lastSyncAt ? ` (${formatRelative(lastSyncAt)})` : ''}. Automatic reconciliation runs on reconnect.
            </span>
          </div>
        )}

        <main className="flex-1 overflow-y-auto p-3 sm:p-4 md:p-6">
          <Outlet />
        </main>
      </div>

      <CommandPalette />
    </div>
  )
}

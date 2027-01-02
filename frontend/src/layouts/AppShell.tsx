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
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Menu,
  X,
  WifiOff,
} from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { useSSE } from '@/hooks/useSSE'
import { LiveIndicator } from '@/components/ui'
import { CommandPalette } from '@/components/CommandPalette'
import { OpsPulseWordmark, ThemeSegmentedControl } from '@/components/AtelierBrand'
import { isAdminDemo, isReadOnly, roleBadgeText } from '@/utils/permissions'
import { cn, formatRelative } from '@/utils/format'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/devices', label: 'Devices', icon: Cpu },
  { to: '/events', label: 'Events', icon: Activity },
  { to: '/incidents', label: 'Incidents', icon: AlertTriangle },
  { to: '/rules', label: 'Rules', icon: GitBranch },
  { to: '/chaos', label: 'Chaos Lab', icon: FlaskConical },
  { to: '/health', label: 'System Health', icon: Server },
  { to: '/notifications', label: 'Notifications', icon: Bell },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function AppShell() {
  const operator = useAppStore((s) => s.operator)
  const clearAuth = useAppStore((s) => s.clearAuth)
  const theme = useAppStore((s) => s.theme)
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
    // Immediately terminate local session without waiting for animation
    const logoutReq = apiFetch('/api/v1/auth/logout', { method: 'POST' }).catch(() => {})
    clearAuth()
    navigate('/login', { replace: true })
    await logoutReq
  }

  const activeItem = NAV_ITEMS.find((n) =>
    n.end ? location.pathname === n.to : location.pathname.startsWith(n.to),
  )
  const activeLabel = location.pathname === '/' ? 'Operations Overview' : activeItem?.label || 'Operations'

  const renderSidebarContent = (isMobile: boolean) => {
    const narrow = !isMobile && collapsed
    return (
      <>
        <div className={cn('flex h-16 items-center border-b border-line/70 px-4 shrink-0', narrow ? 'justify-center px-2' : 'justify-between')}>
          <OpsPulseWordmark compact={narrow} animate={false} />
          {isMobile ? (
            <button
              onClick={() => setMobileMenuOpen(false)}
              className="rounded-control p-1.5 text-ink-faint hover:bg-subtle/70 hover:text-ink transition-colors"
              aria-label="Close navigation menu"
            >
              <X className="h-4 w-4" />
            </button>
          ) : (
            !narrow && (
              <button
                onClick={toggleSidebar}
                className="hidden md:inline-flex rounded-control p-1.5 text-ink-faint hover:bg-subtle/70 hover:text-ink transition-colors"
                aria-label="Collapse sidebar"
              >
                <PanelLeftClose className="h-4 w-4" />
              </button>
            )
          )}
        </div>

        {!isMobile && narrow && (
          <div className="flex justify-center pt-2">
            <button
              onClick={toggleSidebar}
              className="rounded-control p-1.5 text-ink-faint hover:bg-subtle/70 hover:text-ink transition-colors"
              aria-label="Expand sidebar"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          </div>
        )}

        <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-0.5" aria-label="Primary navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              title={narrow ? label : undefined}
              onClick={() => isMobile && setMobileMenuOpen(false)}
              className={({ isActive }) =>
                cn(
                  'group relative flex items-center gap-3 rounded-control px-3 py-2 text-[13px] font-medium transition-all duration-200',
                  isActive
                    ? 'bg-accent-soft text-ink dark:text-accent border border-accent/25 shadow-sm'
                    : 'text-ink-muted border border-transparent hover:bg-subtle/60 hover:text-ink hover:translate-x-[1px]',
                  narrow && 'justify-center px-0',
                )
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <span
                      className="pointer-events-none absolute inset-y-0 left-0 flex items-center"
                      aria-hidden="true"
                    >
                      <span className="h-5 w-[3px] rounded-full bg-accent animate-atelier-scale" />
                    </span>
                  )}
                  <Icon
                    className={cn(
                      'h-4 w-4 shrink-0 transition-colors',
                      isActive ? 'text-accent-ink' : 'text-ink-faint group-hover:text-ink',
                    )}
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  {!narrow && <span className="truncate">{label}</span>}
                  {!narrow && to === '/notifications' && unread && unread.unread > 0 && (
                    <span className="ml-auto rounded-pill bg-crit px-1.5 py-0.5 text-[10px] font-semibold text-white tabular-nums">
                      {unread.unread > 99 ? '99+' : unread.unread}
                    </span>
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-line/70 p-3 shrink-0 space-y-2">
          {!narrow && operator && (
            <div className="rounded-control border border-line/70 bg-elevated/60 px-2.5 py-2 space-y-0.5">
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-xs font-semibold text-ink truncate">{operator.full_name}</span>
                <span
                  className={cn(
                    'rounded-pill border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-[0.06em] shrink-0',
                    operator.role === 'admin'
                      ? 'border-accent/55 bg-accent-soft text-accent-ink'
                      : operator.role === 'admin_demo'
                        ? 'border-dashed border-accent/65 bg-accent-soft/80 text-accent-ink'
                        : operator.role === 'operator'
                          ? 'border-ok/35 bg-ok/10 text-ok'
                          : 'border-line bg-surface/80 text-ink-faint',
                  )}
                >
                  {roleBadgeText(operator.role)}
                </span>
              </div>
              <div className="text-[11px] text-ink-faint truncate">
                {isAdminDemo(operator) ? 'Interactive evaluation workspace' : operator.email}
              </div>
            </div>
          )}
          <button
            onClick={handleLogout}
            className={cn(
              'flex w-full items-center gap-2 rounded-control px-3 py-2 text-xs font-medium text-ink-muted hover:bg-crit/15 hover:text-crit transition-colors',
              narrow && 'justify-center px-0',
            )}
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            {!narrow && <span>Sign out</span>}
          </button>
        </div>
      </>
    )
  }

  return (
    <div className="relative flex h-full bg-canvas text-ink overflow-hidden">
      {/* Extremely subtle ambient architectural texture behind frosted floating shell */}
      <div
        className={cn(
          'pointer-events-none fixed inset-0',
          theme === 'dark' ? 'atelier-photo-dark opacity-[0.16]' : 'atelier-photo-light opacity-[0.40]',
        )}
        aria-hidden="true"
      />

      {/* Desktop floating elevated sidebar */}
      <aside
        className={cn(
          'relative z-20 hidden md:flex flex-col m-3 mr-0 rounded-2xl atelier-glass-strong transition-all duration-200 ease-atelier shrink-0 overflow-hidden',
          collapsed ? 'w-[72px]' : 'w-[244px]',
        )}
      >
        {renderSidebarContent(false)}
      </aside>

      {/* Mobile drawer sidebar */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-50 flex md:hidden bg-black/45 backdrop-blur-sm animate-atelier-fade"
          onClick={() => setMobileMenuOpen(false)}
        >
          <aside
            className="flex w-[270px] max-w-[84vw] flex-col m-2 rounded-2xl atelier-glass-strong overflow-hidden animate-atelier-slide-left"
            onClick={(e) => e.stopPropagation()}
          >
            {renderSidebarContent(true)}
          </aside>
        </div>
      )}

      {/* Main content canvas */}
      <div className="relative z-10 flex flex-1 flex-col min-w-0 overflow-hidden">
        <header className="flex h-16 shrink-0 items-center justify-between gap-2 mx-3 mt-3 px-4 rounded-2xl atelier-glass-strong">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="md:hidden rounded-control border border-line bg-surface/75 p-2 text-ink-muted hover:bg-subtle hover:text-ink transition-colors"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="min-w-0">
              <h1 className="text-sm sm:text-[15px] font-semibold tracking-[-0.02em] text-ink truncate">
                {activeLabel}
              </h1>
              {lastSyncAt && (
                <p className="hidden sm:block text-[10px] text-ink-faint">
                  Synced {formatRelative(lastSyncAt)}
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              onClick={() => setCommandOpen(true)}
              className="hidden lg:flex items-center gap-2 rounded-pill border border-line bg-surface/70 px-3 py-1.5 text-xs text-ink-faint hover:border-accent/40 hover:text-ink transition-all"
              aria-label="Open global search"
            >
              <Search className="h-3.5 w-3.5" />
              <span>Search fleet...</span>
              <kbd className="ml-1 rounded border border-line bg-elevated px-1.5 py-0.5 text-[10px] font-mono">
                Ctrl+K
              </kbd>
            </button>

            {isAdminDemo(operator) && (
              <span
                title="Isolated interactive evaluation workspace. Changes never affect owner data or global settings."
                className="hidden sm:inline-flex items-center gap-1.5 rounded-pill border border-accent/45 bg-accent-soft px-2.5 py-1 text-[11px] font-medium text-accent-ink backdrop-blur-md"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden="true" />
                Evaluation Workspace
              </span>
            )}

            {isReadOnly(operator) && (
              <span
                title="Read-only permissions: monitoring and inspection are enabled; mutations require Operator or Administrator role."
                className="hidden sm:inline-flex items-center gap-1.5 rounded-pill border border-line bg-surface/75 px-2.5 py-1 text-[11px] font-medium text-ink-muted backdrop-blur-md"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-ink-faint" aria-hidden="true" />
                Read-only
              </span>
            )}

            <LiveIndicator status={streamStatus} />

            <button
              onClick={() => navigate('/notifications')}
              className="relative rounded-pill border border-line bg-surface/75 p-2 text-ink-muted hover:border-accent/40 hover:text-ink transition-colors"
              aria-label="Open notifications"
            >
              <Bell className="h-4 w-4" />
              {unread && unread.unread > 0 && (
                <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-[16px] items-center justify-center rounded-pill bg-crit px-1 text-[9px] font-bold text-white tabular-nums">
                  {unread.unread > 99 ? '99+' : unread.unread}
                </span>
              )}
            </button>

            <div className="hidden sm:block">
              <ThemeSegmentedControl size="xs" />
            </div>
          </div>
        </header>

        {/* Non-blocking stale/reconnecting banner preserving previously loaded data */}
        {(streamStatus === 'reconnecting' || streamStatus === 'offline') && (
          <div
            role="status"
            className="mx-3 mt-2 flex items-center gap-2 rounded-control border border-warn/35 bg-warn/10 px-3.5 py-1.5 text-xs text-warn backdrop-blur-md animate-atelier-fade"
          >
            <WifiOff className="h-3.5 w-3.5 shrink-0" />
            <span>
              Live stream {streamStatus === 'reconnecting' ? 'reconnecting' : 'offline'} — showing last synced data
              {lastSyncAt ? ` (${formatRelative(lastSyncAt)})` : ''}. Automatic reconciliation runs on reconnect.
            </span>
          </div>
        )}

        <main className="flex-1 overflow-y-auto px-3 sm:px-4 md:px-6 py-4 sm:py-5">
          <Outlet />
        </main>
      </div>

      <CommandPalette />
    </div>
  )
}

import { lazy, Suspense, useEffect, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { refreshAccessToken } from '@/api/client'
import { SESSION_HINT_KEY, useAppStore } from '@/stores/appStore'
import { AppShell } from '@/layouts/AppShell'
import { OpsPulseLoader } from '@/components/AtelierBrand'
import { Skeleton, ToastContainer } from '@/components/ui'
import LandingPage from '@/pages/LandingPage'
import LoginPage from '@/pages/LoginPage'

// Route-based code splitting for fast initial load
const OverviewPage = lazy(() => import('@/pages/OverviewPage'))
const DevicesPage = lazy(() => import('@/pages/DevicesPage'))
const DeviceDetailPage = lazy(() => import('@/pages/DeviceDetailPage'))
const EventsPage = lazy(() => import('@/pages/EventsPage'))
const IncidentsPage = lazy(() => import('@/pages/IncidentsPage'))
const IncidentDetailPage = lazy(() => import('@/pages/IncidentDetailPage'))
const RulesPage = lazy(() => import('@/pages/RulesPage'))
const ChaosLabPage = lazy(() => import('@/pages/ChaosLabPage'))
const SystemHealthPage = lazy(() => import('@/pages/SystemHealthPage'))
const NotificationsPage = lazy(() => import('@/pages/NotificationsPage'))
const SettingsPage = lazy(() => import('@/pages/SettingsPage'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

function PageFallback() {
  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <Skeleton className="h-24 w-full" />
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
      </div>
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

function ProtectedRoute({ children }: { children: ReactNode }) {
  const operator = useAppStore((s) => s.operator)
  const authReady = useAppStore((s) => s.authReady)

  if (!authReady) {
    return <OpsPulseLoader label="Restoring session..." />
  }
  if (!operator) {
    const params = new URLSearchParams(window.location.search)
    if (params.get('oauth') === 'cookie_blocked') {
      return (
        <Navigate
          to="/login?auth_error=Google%20sign-in%20completed%2C%20but%20your%20browser%20did%20not%20send%20the%20session%20cookie%20back%20to%20the%20API."
          replace
        />
      )
    }
    return <Navigate to="/login" replace />
  }
  return <>{children}</>
}

function HomeGate() {
  const operator = useAppStore((s) => s.operator)
  const authReady = useAppStore((s) => s.authReady)

  if (!authReady) {
    return <OpsPulseLoader label="Initializing OpsPulse..." />
  }
  if (!operator) {
    const params = new URLSearchParams(window.location.search)
    if (params.get('oauth') === 'cookie_blocked') {
      return (
        <Navigate
          to="/login?auth_error=Google%20sign-in%20completed%2C%20but%20your%20browser%20did%20not%20send%20the%20session%20cookie%20back%20to%20the%20API."
          replace
        />
      )
    }
    return <LandingPage />
  }
  return (
    <AppShell />
  )
}

export default function App() {
  const setAuthReady = useAppStore((s) => s.setAuthReady)
  const syncSystemTheme = useAppStore((s) => s.syncSystemTheme)

  // Live sync when user selects "System" theme preference
  useEffect(() => {
    if (!window.matchMedia) return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => syncSystemTheme()
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [syncSystemTheme])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const isOAuthCallback = params.get('oauth') === 'ok'
    let hasHint = false
    try {
      hasHint = localStorage.getItem(SESSION_HINT_KEY) === '1'
    } catch {
      hasHint = false
    }
    if (!hasHint && !isOAuthCallback) {
      setAuthReady(true)
      return
    }
    refreshAccessToken()
      .then((token) => {
        if (isOAuthCallback) {
          params.delete('oauth')
          if (!token) params.set('oauth', 'cookie_blocked')
          const qs = params.toString()
          window.history.replaceState(
            {},
            '',
            `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`,
          )
        }
      })
      .finally(() => setAuthReady(true))
  }, [setAuthReady])

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route path="/landing" element={<LandingPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<HomeGate />}>
              <Route index element={<Suspense fallback={<PageFallback />}><OverviewPage /></Suspense>} />
            </Route>
            <Route
              element={
                <ProtectedRoute>
                  <AppShell />
                </ProtectedRoute>
              }
            >
              <Route path="/devices" element={<Suspense fallback={<PageFallback />}><DevicesPage /></Suspense>} />
              <Route path="/devices/:deviceId" element={<Suspense fallback={<PageFallback />}><DeviceDetailPage /></Suspense>} />
              <Route path="/events" element={<Suspense fallback={<PageFallback />}><EventsPage /></Suspense>} />
              <Route path="/incidents" element={<Suspense fallback={<PageFallback />}><IncidentsPage /></Suspense>} />
              <Route path="/incidents/:incidentId" element={<Suspense fallback={<PageFallback />}><IncidentDetailPage /></Suspense>} />
              <Route path="/rules" element={<Suspense fallback={<PageFallback />}><RulesPage /></Suspense>} />
              <Route path="/chaos" element={<Suspense fallback={<PageFallback />}><ChaosLabPage /></Suspense>} />
              <Route path="/health" element={<Suspense fallback={<PageFallback />}><SystemHealthPage /></Suspense>} />
              <Route path="/notifications" element={<Suspense fallback={<PageFallback />}><NotificationsPage /></Suspense>} />
              <Route path="/settings" element={<Suspense fallback={<PageFallback />}><SettingsPage /></Suspense>} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
        <ToastContainer />
      </BrowserRouter>
    </QueryClientProvider>
  )
}

import { lazy, Suspense, useEffect, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { refreshAccessToken } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { AppShell } from '@/layouts/AppShell'
import { Skeleton, ToastContainer } from '@/components/ui'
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
    <div className="space-y-3 p-2">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-48 w-full" />
    </div>
  )
}

function ProtectedRoute({ children }: { children: ReactNode }) {
  const operator = useAppStore((s) => s.operator)
  const authReady = useAppStore((s) => s.authReady)

  if (!authReady) {
    return (
      <div className="flex h-full items-center justify-center bg-canvas text-xs text-ink-faint">
        Restoring session...
      </div>
    )
  }
  if (!operator) {
    const params = new URLSearchParams(window.location.search)
    if (params.get('oauth') === 'cookie_blocked') {
      return (
        <Navigate
          to="/login?auth_error=Google%20sign-in%20completed%2C%20but%20your%20browser%20did%20not%20send%20the%20session%20cookie%20back%20to%20the%20API.%20Allow%20third-party%20cookies%20for%20this%20site%20or%20try%20a%20standard%20Chrome%2FEdge%20window."
          replace
        />
      )
    }
    return <Navigate to="/login" replace />
  }
  return <>{children}</>
}

export default function App() {
  const setAuthReady = useAppStore((s) => s.setAuthReady)

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const isOAuthCallback = params.get('oauth') === 'ok'
    // Only attempt cookie refresh when a session hint exists OR returning from Google OAuth callback.
    // Prevents unnecessary 401 on fresh /login load while guaranteeing OAuth redirect restoration.
    let hasHint = false
    try {
      hasHint = localStorage.getItem('opspulse_session_hint') === '1'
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
          if (!token) {
            params.set('oauth', 'cookie_blocked')
          }
          const qs = params.toString()
          const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`
          window.history.replaceState({}, '', nextUrl)
        }
      })
      .finally(() => setAuthReady(true))
  }, [setAuthReady])

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <AppShell />
                </ProtectedRoute>
              }
            >
              <Route index element={<Suspense fallback={<PageFallback />}><OverviewPage /></Suspense>} />
              <Route path="devices" element={<Suspense fallback={<PageFallback />}><DevicesPage /></Suspense>} />
              <Route path="devices/:deviceId" element={<Suspense fallback={<PageFallback />}><DeviceDetailPage /></Suspense>} />
              <Route path="events" element={<Suspense fallback={<PageFallback />}><EventsPage /></Suspense>} />
              <Route path="incidents" element={<Suspense fallback={<PageFallback />}><IncidentsPage /></Suspense>} />
              <Route path="incidents/:incidentId" element={<Suspense fallback={<PageFallback />}><IncidentDetailPage /></Suspense>} />
              <Route path="rules" element={<Suspense fallback={<PageFallback />}><RulesPage /></Suspense>} />
              <Route path="chaos" element={<Suspense fallback={<PageFallback />}><ChaosLabPage /></Suspense>} />
              <Route path="health" element={<Suspense fallback={<PageFallback />}><SystemHealthPage /></Suspense>} />
              <Route path="notifications" element={<Suspense fallback={<PageFallback />}><NotificationsPage /></Suspense>} />
              <Route path="settings" element={<Suspense fallback={<PageFallback />}><SettingsPage /></Suspense>} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
        <ToastContainer />
      </BrowserRouter>
    </QueryClientProvider>
  )
}

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { Eye, EyeOff, Loader2, Shield, AlertCircle, ArrowRight } from 'lucide-react'
import { apiFetch, ApiError, getApiBase } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { TokenResponse } from '@/types/api'
import { OpsPulseLoader, OpsPulseWordmark, ThemeSegmentedControl } from '@/components/AtelierBrand'
import { AccessModeSwitch, type AccessMode } from '@/components/AccessModeSwitch'
import { cn } from '@/utils/format'

interface ProvidersState {
  email_password: boolean
  demo_mode: boolean
  admin_demo_enabled?: boolean
  google_oauth_configured: boolean
  google_status_message: string
}

export default function LoginPage() {
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const fromPath =
    (location.state as { from?: { pathname?: string; search?: string } } | null)?.from?.pathname || '/'

  const [mode, setMode] = useState<AccessMode>('viewer')
  const [modeTouched, setModeTouched] = useState(false)
  const [glintKey, setGlintKey] = useState(0)

  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [pending, setPending] = useState(false)
  const [demoPending, setDemoPending] = useState(false)
  const [adminDemoPending, setAdminDemoPending] = useState(false)
  const [error, setError] = useState<string | null>(searchParams.get('auth_error'))
  const [viewerError, setViewerError] = useState<string | null>(searchParams.get('auth_error'))
  const [showSwitchToViewer, setShowSwitchToViewer] = useState(false)
  const [providersLoaded, setProvidersLoaded] = useState(false)
  const [providers, setProviders] = useState<ProvidersState>({
    email_password: true,
    demo_mode: true,
    google_oauth_configured: false,
    google_status_message: '',
  })

  const identifierRef = useRef<HTMLInputElement>(null)

  const setAuth = useAppStore((s) => s.setAuth)
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const authReady = useAppStore((s) => s.authReady)
  const theme = useAppStore((s) => s.theme)

  const isAdminMode = mode === 'admin'

  useEffect(() => {
    const authErr = searchParams.get('auth_error')
    if (authErr) {
      setViewerError(authErr)
      setError(authErr)
    }
  }, [searchParams])

  useEffect(() => {
    if (authReady && operator) {
      navigate(fromPath, { replace: true })
    }
  }, [authReady, operator, navigate, fromPath])

  useEffect(() => {
    apiFetch<ProvidersState>('/api/v1/auth/providers', { skipAuthRetry: true })
      .then(setProviders)
      .catch(() => {
        setProviders((p) => ({ ...p, google_oauth_configured: false }))
      })
      .finally(() => setProvidersLoaded(true))
  }, [])

  const handleModeChange = (next: AccessMode) => {
    if (next === mode) return
    setMode(next)
    setModeTouched(true)
    setError(null)
    setShowSwitchToViewer(false)
    if (next === 'admin') {
      setGlintKey((k) => k + 1)
      window.setTimeout(() => {
        identifierRef.current?.focus({ preventScroll: true })
      }, 280)
    }
  }

  const handleAdminSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (pending || demoPending || adminDemoPending) return
    setError(null)
    setShowSwitchToViewer(false)
    if (!identifier.trim() || !password) {
      setError('Please enter both your email/username and password.')
      return
    }
    setPending(true)
    try {
      const data = await apiFetch<TokenResponse>('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ identifier: identifier.trim(), password }),
        skipAuthRetry: true,
      })

      // Never trust client mode selection as authority — inspect verified backend role.
      const actualRole = data.operator.role
      if (actualRole !== 'admin' && actualRole !== 'operator') {
        // Immediately revoke session cookie so a read-only account never silently enters Admin mode.
        await apiFetch('/api/v1/auth/logout', { method: 'POST', skipAuthRetry: true }).catch(() => {})
        setPassword('')
        setShowSwitchToViewer(true)
        setError(
          `This account has '${actualRole}' (read-only) permissions and cannot sign in through Administrator mode. Switch to Viewer mode to monitor operations, or use an authorized administrator account.`,
        )
        return
      }

      setAuth(data.access_token, data.operator)
      if (actualRole === 'operator') {
        addToast({
          type: 'info',
          title: 'Signed in as Operator',
          description: 'Incident and rule actions are enabled; admin-only settings remain restricted.',
        })
      }
      navigate(fromPath, { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to sign in right now. Please try again.')
    } finally {
      setPending(false)
    }
  }

  const handleDemo = async () => {
    if (pending || demoPending || adminDemoPending) return
    setViewerError(null)
    setDemoPending(true)
    try {
      const data = await apiFetch<TokenResponse>('/api/v1/auth/demo', {
        method: 'POST',
        skipAuthRetry: true,
      })
      setAuth(data.access_token, data.operator)
      navigate(fromPath, { replace: true })
    } catch (err) {
      setViewerError(err instanceof ApiError ? err.message : 'Live demo is temporarily unavailable.')
    } finally {
      setDemoPending(false)
    }
  }

  const handleAdminDemo = async () => {
    if (pending || demoPending || adminDemoPending) return
    setError(null)
    setShowSwitchToViewer(false)
    setAdminDemoPending(true)
    try {
      const data = await apiFetch<TokenResponse>('/api/v1/auth/admin-demo', {
        method: 'POST',
        skipAuthRetry: true,
      })
      setAuth(data.access_token, data.operator)
      navigate(fromPath, { replace: true })
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Admin Demo workspace is temporarily unavailable. Please try again.',
      )
      setAdminDemoPending(false)
    }
  }

  const handleGoogle = () => {
    if (!providers.google_oauth_configured) return
    window.location.href = `${getApiBase()}/api/v1/auth/google/start`
  }

  const googleUnavailable = providersLoaded && !providers.google_oauth_configured
  const showAdminDemo = providers.admin_demo_enabled ?? providers.demo_mode

  if (adminDemoPending) {
    return <OpsPulseLoader label="Initializing evaluation workspace..." />
  }

  return (
    <div
      data-access-mode={mode}
      className="relative min-h-screen flex flex-col bg-canvas text-ink overflow-x-hidden"
    >
      {/* Layer A: Architectural / Mountain Photography Backdrop with subtle mode depth */}
      <div
        data-mode={mode}
        className={cn(
          'pointer-events-none fixed inset-0 atelier-access-backdrop animate-atelier-hero',
          theme === 'dark' ? 'atelier-photo-dark opacity-72' : 'atelier-photo-light opacity-92',
        )}
        aria-hidden="true"
      />

      {/* Base editorial scrim for strong typography contrast */}
      <div
        className="pointer-events-none fixed inset-0"
        style={{ background: 'var(--hero-scrim)' }}
        aria-hidden="true"
      />

      {/* Layer B: Subtle ambient jade whisper in Viewer mode */}
      <div data-mode={mode} className="atelier-viewer-ambient" aria-hidden="true" />

      {/* Layer C: Focused architectural vignette darkening softly in Administrator mode */}
      <div data-mode={mode} className="pointer-events-none fixed inset-0 atelier-access-vignette" aria-hidden="true" />

      {/* Layer D: Signature Directional Champagne-Gold Torch Beam from top-right control */}
      <div
        data-active={isAdminMode ? 'true' : 'false'}
        data-touched={modeTouched ? 'true' : 'false'}
        className="atelier-torch-cone"
        aria-hidden="true"
      />

      {/* Layer E: Micro architectural drafting texture revealed strictly by the beam */}
      <div data-mode={mode} className="atelier-beam-texture" aria-hidden="true" />

      {/* Minimal Header: Theme selector on left, Signature Access Mode Switch anchored top-right */}
      <header className="relative z-20 flex items-center justify-between gap-3 px-4 py-4 sm:px-8 sm:py-5">
        <ThemeSegmentedControl size="xs" />
        <AccessModeSwitch mode={mode} onChange={handleModeChange} />
      </header>

      <main className="relative z-10 flex flex-1 items-center justify-center px-4 pb-12 pt-2 sm:pb-16">
        <div className="w-full max-w-[424px] animate-atelier-up">
          <div
            data-mode={mode}
            className="atelier-glass-strong atelier-sheen atelier-auth-card rounded-2xl p-7 sm:p-8"
          >
            {/* One-shot directional glint sweeping card edge on Viewer -> Administrator */}
            {glintKey > 0 && isAdminMode && (
              <span key={glintKey} className="atelier-card-glint atelier-card-glint-run" aria-hidden="true" />
            )}

            <div className="relative z-10">
              {/* Shared Brand Anchor & Mode Emblem */}
              <div className="flex flex-col items-center text-center pb-4">
                <div
                  className={cn(
                    'mb-4 inline-flex items-center gap-1.5 rounded-pill border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.11em] transition-all duration-400',
                    isAdminMode
                      ? 'border-accent/45 bg-accent-soft text-accent-ink'
                      : 'border-ok/30 bg-ok/10 text-ok',
                  )}
                >
                  {isAdminMode ? (
                    <>
                      <Shield
                        key={`shield-${glintKey}`}
                        className={cn('h-3 w-3', modeTouched && 'animate-atelier-shield-glow')}
                        strokeWidth={2}
                        aria-hidden="true"
                      />
                      <span>Elevated Access</span>
                    </>
                  ) : (
                    <>
                      <Eye
                        className={cn('h-3 w-3', modeTouched && 'animate-atelier-eye-glow')}
                        strokeWidth={2}
                        aria-hidden="true"
                      />
                      <span>Public Access</span>
                    </>
                  )}
                </div>

                <OpsPulseWordmark size="lg" animate={false} className="text-[28px] sm:text-[31px]" />
              </div>

              {/* VIEWER MODE PANEL */}
              <div
                id="access-panel-viewer"
                role="tabpanel"
                aria-labelledby="access-tab-viewer"
                aria-hidden={isAdminMode}
                data-open={!isAdminMode ? 'true' : 'false'}
                className="atelier-mode-panel"
              >
                <div className="atelier-mode-panel-inner">
                  <div className="space-y-5 pt-1">
                    <div className="text-center space-y-2">
                      <h1 className="text-[21px] sm:text-[23px] font-semibold tracking-[-0.025em] text-ink leading-tight">
                        Stay informed.
                      </h1>
                      <p className="text-xs sm:text-[13px] leading-relaxed text-ink-muted max-w-[330px] mx-auto">
                        Monitor live operations, explore device intelligence and understand incidents in real time.
                      </p>
                    </div>

                    {viewerError && (
                      <div
                        role="alert"
                        className="flex items-start gap-2 rounded-control border border-crit/35 bg-crit/10 px-3 py-2.5 text-xs text-crit animate-atelier-scale"
                      >
                        <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                        <span>{viewerError}</span>
                      </div>
                    )}

                    <div className="space-y-3 pt-1">
                      {providers.demo_mode && (
                        <button
                          type="button"
                          onClick={handleDemo}
                          disabled={demoPending || pending || isAdminMode}
                          tabIndex={isAdminMode ? -1 : 0}
                          className="ops-btn-primary w-full py-2.5 text-[13px] font-medium"
                        >
                          {demoPending ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin" />
                              Opening live demo...
                            </>
                          ) : (
                            <>
                              <span>Explore Live Demo</span>
                              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                            </>
                          )}
                        </button>
                      )}

                      <div className="space-y-1.5">
                        <button
                          type="button"
                          onClick={handleGoogle}
                          disabled={!providers.google_oauth_configured || demoPending || pending || isAdminMode}
                          tabIndex={isAdminMode ? -1 : 0}
                          className="ops-btn-secondary w-full py-2.5 text-xs font-medium justify-center"
                          aria-label="Continue with Google"
                        >
                          <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                            <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17z" />
                            <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z" />
                            <path fill="#FBBC05" d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z" />
                            <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z" />
                          </svg>
                          <span>Continue with Google</span>
                        </button>
                        {googleUnavailable && (
                          <p className="text-[11px] text-ink-faint text-center">
                            Google sign-in is currently unavailable.
                          </p>
                        )}
                      </div>
                    </div>

                    <p className="text-[11px] text-ink-faint text-center pt-1">
                      No account required for live demo.
                    </p>
                  </div>
                </div>
              </div>

              {/* ADMINISTRATOR MODE PANEL */}
              <div
                id="access-panel-admin"
                role="tabpanel"
                aria-labelledby="access-tab-admin"
                aria-hidden={!isAdminMode}
                data-open={isAdminMode ? 'true' : 'false'}
                className="atelier-mode-panel"
              >
                <div className="atelier-mode-panel-inner">
                  <div className="space-y-3.5 pt-0.5">
                    <div className="text-center space-y-1">
                      <h1 className="text-[21px] sm:text-[23px] font-semibold tracking-[-0.025em] text-ink leading-tight">
                        Take command.
                      </h1>
                      <p className="text-xs sm:text-[13px] text-ink-muted">
                        Access your secure operations workspace.
                      </p>
                    </div>

                    <form onSubmit={handleAdminSubmit} className="space-y-3 pt-0.5">
                      <div>
                        <label htmlFor="identifier" className="block text-xs font-medium text-ink-muted mb-1">
                          Email or Username
                        </label>
                        <input
                          ref={identifierRef}
                          id="identifier"
                          type="text"
                          autoComplete="username"
                          value={identifier}
                          onChange={(e) => setIdentifier(e.target.value)}
                          className="ops-input"
                          placeholder="name@organization.com"
                          disabled={pending || demoPending || adminDemoPending || !isAdminMode}
                          tabIndex={isAdminMode ? 0 : -1}
                          required={isAdminMode}
                        />
                      </div>

                      <div>
                        <label htmlFor="password" className="block text-xs font-medium text-ink-muted mb-1">
                          Password
                        </label>
                        <div className="relative">
                          <input
                            id="password"
                            type={showPw ? 'text' : 'password'}
                            autoComplete="current-password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            className="ops-input pr-10"
                            placeholder="Enter password"
                            disabled={pending || demoPending || adminDemoPending || !isAdminMode}
                            tabIndex={isAdminMode ? 0 : -1}
                            required={isAdminMode}
                          />
                          <button
                            type="button"
                            onClick={() => setShowPw((v) => !v)}
                            disabled={!isAdminMode}
                            tabIndex={isAdminMode ? 0 : -1}
                            className="absolute right-3 top-1/2 -translate-y-1/2 text-ink-faint hover:text-ink transition-colors"
                            aria-label={showPw ? 'Hide password' : 'Show password'}
                          >
                            {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                          </button>
                        </div>
                      </div>

                      {error && (
                        <div
                          role="alert"
                          className="space-y-2 rounded-control border border-crit/35 bg-crit/10 px-3 py-2.5 text-xs text-crit animate-atelier-scale"
                        >
                          <div className="flex items-start gap-2">
                            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                            <span className="leading-relaxed">{error}</span>
                          </div>
                          {showSwitchToViewer && (
                            <button
                              type="button"
                              onClick={() => handleModeChange('viewer')}
                              className="inline-flex items-center gap-1 text-[11px] font-semibold text-ink hover:text-accent-ink underline underline-offset-2"
                            >
                              Switch to Viewer mode
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </button>
                          )}
                        </div>
                      )}

                      <button
                        type="submit"
                        disabled={pending || demoPending || adminDemoPending || !isAdminMode}
                        tabIndex={isAdminMode ? 0 : -1}
                        className="ops-btn-champagne w-full py-2.5 text-[13px] font-semibold"
                      >
                        {pending ? (
                          <>
                            <Loader2 className="h-4 w-4 animate-spin" />
                            Verifying credentials...
                          </>
                        ) : (
                          <>
                            <Shield className="h-4 w-4" aria-hidden="true" />
                            <span>Sign in as Administrator</span>
                          </>
                        )}
                      </button>
                    </form>

                    {showAdminDemo && (
                      <div className="space-y-2.5 pt-0.5">
                        <div className="relative flex items-center">
                          <div className="flex-grow border-t border-line" />
                          <span className="mx-3 text-[10px] font-medium uppercase tracking-[0.12em] text-ink-faint">
                            or
                          </span>
                          <div className="flex-grow border-t border-line" />
                        </div>

                        <button
                          type="button"
                          onClick={handleAdminDemo}
                          disabled={pending || demoPending || adminDemoPending || !isAdminMode}
                          tabIndex={isAdminMode ? 0 : -1}
                          className={cn(
                            'ops-btn w-full py-2.5 text-[13px] font-medium',
                            'border border-accent/55 bg-surface/65 text-ink dark:bg-surface/55',
                            'hover:bg-accent-soft hover:border-accent hover:-translate-y-[1px]',
                            'shadow-[inset_0_1px_0_rgba(255,250,236,0.5)] dark:shadow-[inset_0_1px_0_rgba(242,222,176,0.12)]',
                            'after:content-[""] after:absolute after:inset-0 after:pointer-events-none',
                            'after:bg-[linear-gradient(110deg,transparent_28%,rgba(200,171,120,0.22)_50%,transparent_72%)]',
                            'after:-translate-x-[110%] hover:after:translate-x-[110%] after:transition-transform after:duration-[620ms]',
                          )}
                        >
                          <Shield className="h-3.5 w-3.5 text-accent-ink" aria-hidden="true" />
                          <span>Explore Admin Demo</span>
                          <ArrowRight className="h-3.5 w-3.5 text-accent-ink" aria-hidden="true" />
                        </button>

                        <p className="text-[11px] text-ink-faint text-center leading-snug">
                          Experience the complete operational workflow. No credentials required.
                        </p>
                      </div>
                    )}

                    {!showAdminDemo && (
                      <p className="text-[11px] text-ink-faint text-center pt-0.5">
                        Authorized personnel only.
                      </p>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  )
}

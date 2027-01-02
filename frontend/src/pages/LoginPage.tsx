import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Eye, EyeOff, Loader2, ShieldCheck, AlertCircle, Sparkles, Lock, ArrowLeft } from 'lucide-react'
import { apiFetch, ApiError, getApiBase } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { TokenResponse } from '@/types/api'
import { OpsPulseWordmark, ThemeSegmentedControl } from '@/components/AtelierBrand'

interface ProvidersState {
  email_password: boolean
  demo_mode: boolean
  google_oauth_configured: boolean
  google_status_message: string
}

export default function LoginPage() {
  const [searchParams] = useSearchParams()
  const [identifier, setIdentifier] = useState(import.meta.env.DEV ? 'operator@opspulse.local' : '')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [pending, setPending] = useState(false)
  const [demoPending, setDemoPending] = useState(false)
  const [error, setError] = useState<string | null>(searchParams.get('auth_error'))
  const [providers, setProviders] = useState<ProvidersState>({
    email_password: true,
    demo_mode: true,
    google_oauth_configured: false,
    google_status_message: 'Checking authentication providers...',
  })
  const setAuth = useAppStore((s) => s.setAuth)
  const operator = useAppStore((s) => s.operator)
  const authReady = useAppStore((s) => s.authReady)
  const theme = useAppStore((s) => s.theme)
  const navigate = useNavigate()

  useEffect(() => {
    const authErr = searchParams.get('auth_error')
    if (authErr) setError(authErr)
  }, [searchParams])

  useEffect(() => {
    if (authReady && operator) {
      navigate('/', { replace: true })
    }
  }, [authReady, operator, navigate])

  useEffect(() => {
    apiFetch<ProvidersState>('/api/v1/auth/providers', { skipAuthRetry: true })
      .then(setProviders)
      .catch(() => {
        setProviders((p) => ({
          ...p,
          google_status_message: 'Awaiting GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET configuration.',
        }))
      })
  }, [])

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (pending || demoPending) return
    setError(null)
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
      setAuth(data.access_token, data.operator)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to sign in right now. Please try again.')
    } finally {
      setPending(false)
    }
  }

  const handleDemo = async () => {
    if (pending || demoPending) return
    setError(null)
    setDemoPending(true)
    try {
      const data = await apiFetch<TokenResponse>('/api/v1/auth/demo', {
        method: 'POST',
        skipAuthRetry: true,
      })
      setAuth(data.access_token, data.operator)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Demo workspace unavailable.')
    } finally {
      setDemoPending(false)
    }
  }

  const handleGoogle = () => {
    if (!providers.google_oauth_configured) {
      setError(providers.google_status_message)
      return
    }
    window.location.href = `${getApiBase()}/api/v1/auth/google/start`
  }

  return (
    <div className="relative min-h-screen flex flex-col bg-canvas text-ink overflow-x-hidden">
      {/* Subtle full-bleed architectural photography */}
      <div
        className={`pointer-events-none fixed inset-0 animate-atelier-hero ${
          theme === 'dark' ? 'atelier-photo-dark opacity-70' : 'atelier-photo-light opacity-90'
        }`}
        aria-hidden="true"
      />
      <div
        className="pointer-events-none fixed inset-0"
        style={{ background: 'var(--hero-scrim)' }}
        aria-hidden="true"
      />

      {/* Minimal top bar */}
      <header className="relative z-10 flex items-center justify-between px-5 py-5 sm:px-8">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink transition-colors"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Overview
        </Link>
        <ThemeSegmentedControl size="xs" />
      </header>

      <main className="relative z-10 flex flex-1 items-center justify-center px-4 pb-12 pt-2">
        <div className="w-full max-w-[420px] space-y-6 animate-atelier-up">
          <div className="flex flex-col items-center text-center gap-3">
            <OpsPulseWordmark />
            <div>
              <h1 className="text-2xl font-semibold tracking-[-0.03em] text-ink">Sign in</h1>
              <p className="text-xs text-ink-muted mt-1">
                Real-time visibility. Reliable operations.
              </p>
            </div>
          </div>

          <div className="atelier-glass-strong atelier-sheen relative rounded-2xl p-6 sm:p-7 space-y-4">
            <div className="relative z-10 space-y-4">
              {/* Method A: Google OAuth 2.0 / OIDC */}
              <div className="space-y-1.5">
                <button
                  type="button"
                  onClick={handleGoogle}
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
                  {!providers.google_oauth_configured && (
                    <span className="ml-auto inline-flex items-center gap-1 rounded-pill bg-warn/15 px-2 py-0.5 text-[10px] text-warn">
                      <Lock className="h-2.5 w-2.5" /> Local OAuth off
                    </span>
                  )}
                </button>
                {!providers.google_oauth_configured && (
                  <p className="text-[10px] text-ink-faint text-center">
                    Google Sign-In is disabled in this isolated local environment.
                  </p>
                )}
              </div>

              <div className="relative flex items-center py-0.5">
                <div className="flex-grow border-t border-line" />
                <span className="mx-3 text-[10px] uppercase tracking-[0.08em] text-ink-faint">
                  or continue with email
                </span>
                <div className="flex-grow border-t border-line" />
              </div>

              {/* Method B: Email / Password */}
              <form onSubmit={handleSubmit} className="space-y-3.5">
                <div>
                  <label htmlFor="identifier" className="block text-xs font-medium text-ink-muted mb-1.5">
                    Email or Username
                  </label>
                  <input
                    id="identifier"
                    type="text"
                    autoComplete="username"
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    className="ops-input"
                    placeholder={import.meta.env.DEV ? 'operator@opspulse.local' : 'you@company.com'}
                    disabled={pending || demoPending}
                    required
                  />
                </div>

                <div>
                  <label htmlFor="password" className="block text-xs font-medium text-ink-muted mb-1.5">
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
                      disabled={pending || demoPending}
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowPw((v) => !v)}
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
                    className="flex items-start gap-2 rounded-control border border-crit/35 bg-crit/10 px-3 py-2.5 text-xs text-crit animate-atelier-scale"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{error}</span>
                  </div>
                )}

                <button type="submit" disabled={pending || demoPending} className="ops-btn-primary w-full py-2.5">
                  {pending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Signing in...
                    </>
                  ) : (
                    'Sign in to OpsPulse'
                  )}
                </button>
              </form>

              {/* Method C: Prominent Restricted Demo Workspace */}
              {providers.demo_mode && (
                <button
                  type="button"
                  onClick={handleDemo}
                  disabled={pending || demoPending}
                  className="ops-btn w-full py-2.5 text-xs border border-accent/45 bg-accent-soft text-accent-ink hover:bg-accent/20"
                >
                  {demoPending ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Opening Demo Workspace...
                    </>
                  ) : (
                    <>
                      <Sparkles className="h-3.5 w-3.5" />
                      Explore Demo Workspace (Restricted Role)
                    </>
                  )}
                </button>
              )}

              {/* Local development evaluation credentials (dead-code-eliminated in production builds) */}
              {import.meta.env.DEV && (
                <div className="rounded-control border border-line bg-elevated/80 px-3.5 py-2.5 text-[11px] text-ink-muted space-y-1">
                  <div className="flex items-center gap-1.5 font-medium text-ink">
                    <ShieldCheck className="h-3.5 w-3.5 text-ok" />
                    Local Evaluation Credentials
                  </div>
                  <div className="font-mono text-[11px] text-ink-muted">
                    operator@opspulse.local / OpsPulse!Local2026
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setIdentifier('operator@opspulse.local')
                      setPassword('OpsPulse!Local2026')
                    }}
                    className="text-accent-ink hover:underline font-medium"
                  >
                    Autofill local demo credentials
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  )
}

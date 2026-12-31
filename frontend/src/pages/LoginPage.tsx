import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Radio, Eye, EyeOff, Loader2, ShieldCheck, AlertCircle } from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { TokenResponse } from '@/types/api'

export default function LoginPage() {
  const [identifier, setIdentifier] = useState('operator@opspulse.local')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const setAuth = useAppStore((s) => s.setAuth)
  const navigate = useNavigate()

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (pending) return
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
      if (err instanceof ApiError) {
        setError(err.message)
      } else {
        setError('Unable to sign in right now. Please try again.')
      }
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="min-h-full flex items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-md space-y-6">
        <div className="flex flex-col items-center text-center gap-2.5">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent text-white shadow-lg shadow-accent/25">
            <Radio className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-ink">OpsPulse</h1>
            <p className="text-xs text-ink-muted mt-0.5">
              Real-time operations. Reliable by design.
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="ops-card p-6 space-y-4 shadow-xl">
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
              placeholder="operator@opspulse.local"
              disabled={pending}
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
                placeholder="Enter operator password"
                disabled={pending}
                required
              />
              <button
                type="button"
                onClick={() => setShowPw((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-faint hover:text-ink"
                aria-label={showPw ? 'Hide password' : 'Show password'}
              >
                {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-control border border-crit/30 bg-crit/10 px-3 py-2 text-xs text-crit"
            >
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <button type="submit" disabled={pending} className="ops-btn-primary w-full py-2.5">
            {pending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Signing in...
              </>
            ) : (
              'Sign in to OpsPulse'
            )}
          </button>

          <div className="rounded-control border border-line bg-elevated px-3 py-2.5 text-[11px] text-ink-muted space-y-1">
            <div className="flex items-center gap-1.5 font-medium text-ink">
              <ShieldCheck className="h-3.5 w-3.5 text-ok" />
              Local Demo Operator Credentials
            </div>
            <div className="font-mono text-[11px] text-ink-secondary">
              operator@opspulse.local / OpsPulse!Local2026
            </div>
            <button
              type="button"
              onClick={() => {
                setIdentifier('operator@opspulse.local')
                setPassword('OpsPulse!Local2026')
              }}
              className="text-accent hover:underline font-medium"
            >
              Autofill local demo credentials
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

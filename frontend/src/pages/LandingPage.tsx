import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Activity,
  ArrowRight,
  GitBranch,
  Layers,
  Loader2,
  Lock,
  Radio,
  ShieldCheck,
  Sparkles,
  ExternalLink,
  AlertCircle,
} from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { TokenResponse } from '@/types/api'
import { OpsPulseWordmark, ThemeSegmentedControl } from '@/components/AtelierBrand'

const CAPABILITIES = [
  {
    icon: ShieldCheck,
    title: 'Idempotent Event Ingestion',
    description:
      'Database-enforced uniqueness, payload conflict detection, device API keys, and atomic event-to-job persistence.',
  },
  {
    icon: Layers,
    title: 'Durable PostgreSQL Queue',
    description:
      'SKIP LOCKED worker claiming, lease recovery, exponential backoff with jitter, dead-letter inspection, and manual retry.',
  },
  {
    icon: GitBranch,
    title: 'Dynamic Rules & Sandbox',
    description:
      'Threshold, inactivity, and event-type detection with explainable evaluation traces and zero-mutation dry-run testing.',
  },
  {
    icon: Activity,
    title: 'Correlated Incidents',
    description:
      'Partial unique indexing prevents alert storms while preserving audit timelines and server-validated lifecycle transitions.',
  },
  {
    icon: Radio,
    title: 'Real-Time SSE Telemetry',
    description:
      'Cross-process push backed by PostgreSQL LISTEN/NOTIFY with automatic reconnection and authoritative reconciliation.',
  },
  {
    icon: Lock,
    title: 'First-Party Security',
    description:
      'Argon2id hashing, Google OAuth 2.0 with PKCE, role-based access control, and isolated restricted demo evaluation.',
  },
]

export default function LandingPage() {
  const theme = useAppStore((s) => s.theme)
  const setAuth = useAppStore((s) => s.setAuth)
  const navigate = useNavigate()
  const [demoLoading, setDemoLoading] = useState(false)
  const [demoError, setDemoError] = useState<string | null>(null)

  const handleExploreDemo = async () => {
    if (demoLoading) return
    setDemoError(null)
    setDemoLoading(true)
    try {
      const data = await apiFetch<TokenResponse>('/api/v1/auth/demo', {
        method: 'POST',
        skipAuthRetry: true,
      })
      setAuth(data.access_token, data.operator)
      navigate('/', { replace: true })
    } catch (err) {
      setDemoError(err instanceof ApiError ? err.message : 'Demo workspace is temporarily unavailable.')
    } finally {
      setDemoLoading(false)
    }
  }

  return (
    <div className="relative min-h-screen overflow-x-hidden bg-canvas text-ink">
      {/* Subtle architectural / alpine hero photography backdrop */}
      <div
        className={`pointer-events-none fixed inset-0 animate-atelier-hero ${
          theme === 'dark' ? 'atelier-photo-dark opacity-75' : 'atelier-photo-light opacity-95'
        }`}
        aria-hidden="true"
      />
      <div
        className="pointer-events-none fixed inset-0"
        style={{ background: 'var(--hero-scrim)' }}
        aria-hidden="true"
      />

      {/* Top minimal navigation */}
      <header className="relative z-20 mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-5 sm:px-8">
        <Link to="/" className="focus:outline-none focus:ring-2 focus:ring-accent/40 rounded-control">
          <OpsPulseWordmark />
        </Link>

        <nav className="flex items-center gap-2.5 sm:gap-3" aria-label="Landing navigation">
          <ThemeSegmentedControl size="xs" />
          <Link to="/login" className="ops-btn-secondary text-xs px-3.5 py-2 whitespace-nowrap">
            Sign In
          </Link>
        </nav>
      </header>

      {/* Editorial Hero */}
      <main className="relative z-10 mx-auto max-w-6xl px-5 pb-20 pt-10 sm:px-8 sm:pt-20">
        <div className="max-w-3xl space-y-6">
          <div className="inline-flex items-center gap-2 rounded-pill border border-accent/35 bg-surface/65 px-3 py-1 text-[11px] font-medium tracking-[0.06em] uppercase text-accent-ink backdrop-blur-md animate-atelier-up">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden="true" />
            Precision engineering. Intelligent operations.
          </div>

          <h1 className="text-4xl font-semibold tracking-[-0.04em] leading-[1.03] text-ink sm:text-6xl lg:text-[72px] animate-atelier-up atelier-delay-1">
            Monitor.
            <br />
            Detect.
            <br />
            <span className="text-accent-ink">Respond.</span>
          </h1>

          <p className="max-w-xl text-sm sm:text-base leading-relaxed text-ink-muted animate-atelier-up atelier-delay-2">
            An enterprise operations platform built for unreliable networks and continuous fleet telemetry — combining
            idempotent ingestion, durable job processing, dynamic rules, correlated incidents, and real-time visibility.
          </p>

          <div className="flex flex-wrap items-center gap-3 pt-2 animate-atelier-up atelier-delay-3">
            <button
              type="button"
              onClick={handleExploreDemo}
              disabled={demoLoading}
              className="ops-btn-primary px-6 py-3 text-sm"
            >
              {demoLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Opening Demo Workspace...
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Explore Demo
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
            <Link to="/login" className="ops-btn-secondary px-6 py-3 text-sm">
              Sign In
            </Link>
          </div>

          {demoError && (
            <div
              role="alert"
              className="inline-flex items-center gap-2 rounded-control border border-crit/35 bg-surface/85 px-3.5 py-2 text-xs text-crit backdrop-blur-md"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{demoError}</span>
            </div>
          )}
        </div>

        {/* Core Capabilities Grid */}
        <section className="mt-20 sm:mt-24 space-y-6" aria-labelledby="capabilities-heading">
          <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-2 border-b border-line/70 pb-4">
            <div>
              <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-accent-ink">
                Architecture
              </p>
              <h2 id="capabilities-heading" className="text-xl sm:text-2xl font-semibold tracking-tight text-ink mt-1">
                Reliable by design
              </h2>
            </div>
            <p className="text-xs text-ink-muted max-w-sm">
              Focused, open-source components engineered for predictable recovery under failure.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {CAPABILITIES.map(({ icon: Icon, title, description }, idx) => (
              <article
                key={title}
                className={`ops-card-interactive atelier-sheen p-6 space-y-3 animate-atelier-up ${
                  idx < 4 ? `atelier-delay-${idx + 1}` : ''
                }`}
              >
                <div className="relative z-10 flex h-9 w-9 items-center justify-center rounded-control border border-accent/30 bg-accent-soft text-accent-ink">
                  <Icon className="h-4 w-4" aria-hidden="true" />
                </div>
                <h3 className="relative z-10 text-sm font-semibold tracking-tight text-ink">{title}</h3>
                <p className="relative z-10 text-xs leading-relaxed text-ink-muted">{description}</p>
              </article>
            ))}
          </div>
        </section>
      </main>

      {/* Minimal Editorial Footer */}
      <footer className="relative z-10 border-t border-line/70 bg-surface/40 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-col sm:flex-row items-center justify-between gap-3 px-5 py-6 sm:px-8 text-xs text-ink-faint">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-ink">OpsPulse</span>
            <span>·</span>
            <span>Real-time visibility. Reliable operations.</span>
          </div>
          <div className="flex items-center gap-4">
            <a
              href="https://github.com/nithishjaikumar/OpsPulse"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 hover:text-ink transition-colors"
            >
              GitHub <ExternalLink className="h-3 w-3" />
            </a>
            <a
              href="/api/v1/auth/providers"
              target="_blank"
              rel="noreferrer"
              className="hover:text-ink transition-colors"
            >
              Auth Status
            </a>
            <Link to="/login" className="hover:text-ink transition-colors">
              Sign In
            </Link>
          </div>
        </div>
      </footer>
    </div>
  )
}

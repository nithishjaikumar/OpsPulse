import { useEffect, useState } from 'react'
import { Sun, Moon, RefreshCw } from 'lucide-react'
import { useAppStore, type ThemePreference } from '@/stores/appStore'
import { cn } from '@/utils/format'

/**
 * Clean, minimal typographic OpsPulse wordmark.
 * Light edition: Onyx (#191919). Dark edition: Titanium (#E4E7EB).
 * No square icon, no pulse symbol, no internal subtitle.
 */
export function OpsPulseWordmark({
  compact = false,
  animate = true,
  size = 'md',
  className,
}: {
  compact?: boolean
  animate?: boolean
  size?: 'sm' | 'md' | 'lg'
  className?: string
}) {
  if (compact) {
    return (
      <span
        className={cn(
          'inline-flex h-8 w-8 items-center justify-center text-[15px] font-semibold tracking-[-0.04em] text-ink select-none',
          className,
        )}
        aria-label="OpsPulse"
      >
        O
      </span>
    )
  }

  const sizeCls =
    size === 'lg'
      ? 'text-[34px] sm:text-[40px] tracking-[-0.035em]'
      : size === 'sm'
        ? 'text-[16px] tracking-[-0.025em]'
        : 'text-[18px] tracking-[-0.03em]'

  return (
    <span
      className={cn(
        'inline-block font-semibold leading-none text-ink select-none',
        sizeCls,
        animate && 'animate-atelier-fade',
        className,
      )}
    >
      OpsPulse
    </span>
  )
}

/**
 * Approved full-workspace loading screen:
 * - Centered OpsPulse typographic wordmark (34-40px)
 * - Small muted status text ("Loading workspace...")
 * - Thin horizontal champagne-gold indeterminate loading bar (~220px x 4px)
 * - Extremely subtle minimal curved background surfaces near the bottom
 */
export function OpsPulseLoader({
  label = 'Loading workspace...',
  error,
  onRetry,
  onBackToLogin,
}: {
  label?: string
  error?: string | null
  onRetry?: () => void
  onBackToLogin?: () => void
}) {
  const theme = useAppStore((s) => s.theme)
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    setSlow(false)
    if (error) return
    const timer = window.setTimeout(() => setSlow(true), 4500)
    return () => window.clearTimeout(timer)
  }, [error])

  const displayLabel = error
    ? error
    : slow
      ? 'Connecting to the workspace...'
      : label

  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy={!error}
      className="relative flex min-h-screen w-full flex-col items-center justify-center overflow-hidden bg-canvas px-6 text-ink"
    >
      {/* Extremely subtle minimal architectural curves near the bottom */}
      <svg
        viewBox="0 0 1440 320"
        preserveAspectRatio="none"
        className="pointer-events-none fixed inset-x-0 bottom-0 h-[38vh] w-full"
        aria-hidden="true"
      >
        <path
          d="M0,210 C340,120 720,280 1440,150 L1440,320 L0,320 Z"
          fill={theme === 'dark' ? 'rgba(255,255,255,0.025)' : 'rgba(229,225,218,0.52)'}
        />
        <path
          d="M0,255 C420,185 960,305 1440,210 L1440,320 L0,320 Z"
          fill={theme === 'dark' ? 'rgba(200,171,120,0.035)' : 'rgba(216,210,198,0.38)'}
        />
      </svg>

      <div className="relative z-10 flex flex-col items-center text-center">
        <OpsPulseWordmark size="lg" animate />

        <p
          className={cn(
            'mt-3.5 text-[13px] sm:text-[14px] tracking-[0.01em] animate-atelier-fade atelier-delay-1',
            error ? 'text-crit max-w-sm' : 'text-ink-faint',
          )}
        >
          {displayLabel}
        </p>

        {!error ? (
          <div
            className="atelier-loader-track mt-6 h-[4px] w-[200px] sm:w-[228px] animate-atelier-fade atelier-delay-2"
            aria-hidden="true"
          >
            <div className="atelier-loader-bar" />
          </div>
        ) : (
          <div className="mt-6 flex items-center gap-2.5">
            {onRetry && (
              <button type="button" onClick={onRetry} className="ops-btn-primary text-xs py-2 px-4">
                <RefreshCw className="h-3.5 w-3.5" /> Retry
              </button>
            )}
            {onBackToLogin && (
              <button type="button" onClick={onBackToLogin} className="ops-btn-secondary text-xs py-2 px-4">
                Return to Sign in
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

/**
 * Two-way theme selector: Light (Porcelain) / Dark (Obsidian).
 */
export function ThemeSegmentedControl({
  size = 'sm',
  className,
}: {
  size?: 'xs' | 'sm'
  className?: string
}) {
  const pref = useAppStore((s) => s.themePreference)
  const setThemePreference = useAppStore((s) => s.setThemePreference)

  const options: Array<{ id: ThemePreference; label: string; icon: typeof Sun }> = [
    { id: 'light', label: 'Light', icon: Sun },
    { id: 'dark', label: 'Dark', icon: Moon },
  ]

  return (
    <div
      role="group"
      aria-label="Theme selection"
      className={cn(
        'inline-flex items-center rounded-pill border border-line bg-surface/75 p-0.5 backdrop-blur-md',
        className,
      )}
    >
      {options.map(({ id, label, icon: Icon }) => {
        const active = pref === id
        return (
          <button
            key={id}
            type="button"
            onClick={() => setThemePreference(id)}
            aria-pressed={active}
            aria-label={`${label} theme`}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-pill font-medium transition-all duration-200',
              size === 'xs' ? 'px-2.5 py-1 text-[11px]' : 'px-3 py-1 text-xs',
              active
                ? 'bg-ink text-canvas dark:bg-accent dark:text-[#121417] shadow-sm'
                : 'text-ink-muted hover:text-ink',
            )}
          >
            <Icon className={size === 'xs' ? 'h-3 w-3' : 'h-3.5 w-3.5'} aria-hidden="true" />
            <span>{label}</span>
          </button>
        )
      })}
    </div>
  )
}

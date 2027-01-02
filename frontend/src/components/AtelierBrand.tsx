import { Sun, Moon, Monitor } from 'lucide-react'
import { useAppStore, type ThemePreference } from '@/stores/appStore'
import { cn } from '@/utils/format'

/**
 * Original OpsPulse geometric pulse-wave SVG mark with champagne gold accent.
 * Supports subtle SVG stroke-dashoffset reveal (~540ms, respects reduced motion).
 */
export function OpsPulseMark({
  className = 'h-8 w-8',
  animate = true,
  loop = false,
}: {
  className?: string
  animate?: boolean
  loop?: boolean
}) {
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-[10px] bg-ink dark:bg-[#15181E] border border-line-strong/40 dark:border-accent/35 shadow-sm',
        className,
      )}
      aria-hidden="true"
    >
      <svg viewBox="0 0 32 32" className="h-[72%] w-[72%]" fill="none">
        <path
          d="M3.5 17H8.5L11.5 9.5L15.8 23L19.2 13L22 17H26.5"
          stroke="rgb(var(--accent))"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={loop ? 'animate-atelier-wave-loop' : animate ? 'animate-atelier-wave' : undefined}
        />
        <circle cx="27.5" cy="17" r="1.6" fill="rgb(var(--accent))" />
      </svg>
    </span>
  )
}

export function OpsPulseWordmark({
  compact = false,
  animate = true,
  className,
}: {
  compact?: boolean
  animate?: boolean
  className?: string
}) {
  return (
    <div className={cn('inline-flex items-center gap-2.5 select-none', className)}>
      <OpsPulseMark className="h-8 w-8" animate={animate} />
      {!compact && (
        <div
          className={cn(
            'leading-tight',
            animate && 'animate-atelier-fade atelier-delay-2',
          )}
        >
          <div className="text-[15px] font-semibold tracking-[-0.02em] text-ink">OpsPulse</div>
          <div className="text-[10px] tracking-[0.06em] uppercase text-ink-faint">Atelier</div>
        </div>
      )}
    </div>
  )
}

export function OpsPulseLoader({ label = 'Restoring session...' }: { label?: string }) {
  return (
    <div className="flex h-full min-h-[200px] flex-col items-center justify-center gap-3 bg-canvas text-ink-muted">
      <OpsPulseMark className="h-11 w-11" loop />
      <p className="text-xs tracking-wide">{label}</p>
    </div>
  )
}

/**
 * Three-way theme selector: Light (Porcelain) / Dark (Obsidian) / System.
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
    { id: 'system', label: 'System', icon: Monitor },
  ]

  return (
    <div
      role="group"
      aria-label="Theme preference"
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
              size === 'xs' ? 'px-2 py-1 text-[11px]' : 'px-2.5 py-1 text-xs',
              active
                ? 'bg-ink text-canvas dark:bg-accent dark:text-[#121417] shadow-sm'
                : 'text-ink-muted hover:text-ink',
            )}
          >
            <Icon className={size === 'xs' ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
            <span className={size === 'xs' ? 'hidden sm:inline' : ''}>{label}</span>
          </button>
        )
      })}
    </div>
  )
}

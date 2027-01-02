import { useRef, type KeyboardEvent } from 'react'
import { Eye, Shield } from 'lucide-react'
import { cn } from '@/utils/format'

export type AccessMode = 'viewer' | 'admin'

interface AccessModeSwitchProps {
  mode: AccessMode
  onChange: (mode: AccessMode) => void
  className?: string
}

/**
 * Precision-engineered dual-mode authentication switch (Viewer / Administrator).
 * - Sliding spring indicator using GPU transform only.
 * - Restrained jade illumination for Viewer; focused champagne-gold illumination for Administrator.
 * - Accessible tablist semantics with Arrow/Home/End keyboard navigation.
 * - This is an authentication-mode selector only; it never grants permissions.
 */
export function AccessModeSwitch({ mode, onChange, className }: AccessModeSwitchProps) {
  const viewerRef = useRef<HTMLButtonElement>(null)
  const adminRef = useRef<HTMLButtonElement>(null)
  const isAdminMode = mode === 'admin'

  const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault()
      const next: AccessMode = isAdminMode ? 'viewer' : 'admin'
      onChange(next)
      ;(next === 'admin' ? adminRef.current : viewerRef.current)?.focus()
    } else if (e.key === 'Home') {
      e.preventDefault()
      onChange('viewer')
      viewerRef.current?.focus()
    } else if (e.key === 'End') {
      e.preventDefault()
      onChange('admin')
      adminRef.current?.focus()
    }
  }

  return (
    <div
      role="tablist"
      aria-label="Access mode selector"
      onKeyDown={handleKeyDown}
      className={cn(
        'relative grid grid-cols-2 items-center rounded-pill p-1 select-none',
        'w-[228px] sm:w-[258px]',
        'border backdrop-blur-xl transition-all duration-500 ease-atelier',
        isAdminMode
          ? 'bg-surface/85 border-accent/45 shadow-[0_6px_26px_-8px_rgba(179,154,104,0.48),inset_0_1px_0_rgba(255,250,236,0.65)] dark:bg-[#16181c]/88 dark:border-accent/45 dark:shadow-[0_10px_30px_-8px_rgba(200,171,120,0.34),inset_0_1px_0_rgba(242,222,176,0.18)]'
          : 'bg-surface/78 border-line/90 shadow-[0_6px_20px_-10px_rgba(25,25,25,0.16),inset_0_1px_0_rgba(255,255,255,0.8)] dark:bg-[#16181c]/80 dark:border-white/10 dark:shadow-[0_8px_24px_-10px_rgba(0,0,0,0.65),inset_0_1px_0_rgba(255,255,255,0.08)]',
        className,
      )}
    >
      {/* Focused subtle ambient lamp halo behind active half */}
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute -inset-2 -z-10 rounded-pill blur-xl transition-all duration-500 ease-atelier',
          isAdminMode
            ? 'opacity-80 bg-[radial-gradient(circle_at_74%_50%,rgba(200,171,120,0.42),transparent_68%)]'
            : 'opacity-55 bg-[radial-gradient(circle_at_26%_50%,rgba(86,135,115,0.28),transparent_68%)] dark:bg-[radial-gradient(circle_at_26%_50%,rgba(101,201,165,0.22),transparent_68%)]',
        )}
      />

      {/* Sliding spring capsule */}
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-y-1 left-1 w-[calc(50%-4px)] rounded-pill transition-all duration-[460ms]',
          'ease-[cubic-bezier(0.34,1.22,0.44,1)]',
          isAdminMode
            ? 'translate-x-full bg-gradient-to-b from-[#cbb283] via-[#b89f6d] to-[#a78d5b] dark:from-[#d7bc8a] dark:via-[#c5a874] dark:to-[#b0935d] shadow-[0_4px_14px_-2px_rgba(179,154,104,0.58),inset_0_1px_0_rgba(255,252,240,0.62)]'
            : 'translate-x-0 bg-gradient-to-b from-white to-[#f1efe9] dark:from-[#262b33] dark:to-[#1e2228] border border-ok/25 dark:border-ok/30 shadow-[0_2px_10px_-3px_rgba(25,25,25,0.14),inset_0_1px_0_rgba(255,255,255,0.9)] dark:shadow-[0_4px_14px_-4px_rgba(0,0,0,0.6),inset_0_1px_0_rgba(255,255,255,0.12)]',
        )}
      />

      <button
        ref={viewerRef}
        type="button"
        role="tab"
        id="access-tab-viewer"
        aria-selected={!isAdminMode}
        aria-controls="access-panel-viewer"
        tabIndex={!isAdminMode ? 0 : -1}
        onClick={() => onChange('viewer')}
        className={cn(
          'relative z-10 inline-flex items-center justify-center gap-1.5 rounded-pill py-1.5 px-2.5 text-[11px] sm:text-xs font-medium',
          'transition-colors duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-ok/50',
          !isAdminMode ? 'text-ink' : 'text-ink-faint hover:text-ink',
        )}
      >
        <Eye
          className={cn(
            'h-3.5 w-3.5 shrink-0 transition-all duration-300',
            !isAdminMode ? 'text-ok' : 'text-ink-faint',
          )}
          strokeWidth={2}
          aria-hidden="true"
        />
        <span>Viewer</span>
      </button>

      <button
        ref={adminRef}
        type="button"
        role="tab"
        id="access-tab-admin"
        aria-selected={isAdminMode}
        aria-controls="access-panel-admin"
        tabIndex={isAdminMode ? 0 : -1}
        onClick={() => onChange('admin')}
        className={cn(
          'relative z-10 inline-flex items-center justify-center gap-1.5 rounded-pill py-1.5 px-2.5 text-[11px] sm:text-xs font-medium',
          'transition-colors duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60',
          isAdminMode ? 'text-[#18140d]' : 'text-ink-faint hover:text-ink',
        )}
      >
        <Shield
          className={cn(
            'h-3.5 w-3.5 shrink-0 transition-all duration-300',
            isAdminMode ? 'text-[#18140d]' : 'text-ink-faint',
          )}
          strokeWidth={2}
          aria-hidden="true"
        />
        <span>Administrator</span>
      </button>
    </div>
  )
}

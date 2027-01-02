import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Info,
  X,
  AlertTriangle,
  RefreshCw,
  OctagonAlert,
} from 'lucide-react'
import { useAppStore, type StreamStatus } from '@/stores/appStore'
import { cn } from '@/utils/format'

export function Badge({
  children,
  variant = 'neutral',
  className,
}: {
  children: ReactNode
  variant?: 'neutral' | 'ok' | 'warn' | 'crit' | 'info' | 'accent'
  className?: string
}) {
  const styles: Record<string, string> = {
    neutral: 'bg-subtle/75 text-ink-muted border-line',
    ok: 'bg-ok/15 text-ok border-ok/30',
    warn: 'bg-warn/15 text-warn border-warn/30',
    crit: 'bg-crit/15 text-crit border-crit/30',
    info: 'bg-info/15 text-info border-info/30',
    accent: 'bg-accent-soft text-accent-ink border-accent/35',
  }
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-pill border px-2.5 py-0.5 text-[11px] font-medium whitespace-nowrap tracking-[0.01em]',
        styles[variant],
        className,
      )}
    >
      {children}
    </span>
  )
}

export function SeverityBadge({ severity, pulse = false }: { severity: string; pulse?: boolean }) {
  const isCrit = severity === 'critical'
  const isWarn = severity === 'warning'
  const v = isCrit ? 'crit' : isWarn ? 'warn' : 'info'
  const Icon = isCrit ? OctagonAlert : isWarn ? AlertTriangle : Info
  return (
    <Badge variant={v} className={cn(isCrit && pulse && 'animate-atelier-crit-dot')}>
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span className="capitalize">{severity}</span>
    </Badge>
  )
}

export function ConnectionBadge({ status }: { status: string }) {
  const map: Record<string, { variant: 'ok' | 'crit' | 'neutral'; label: string; dot: string }> = {
    online: { variant: 'ok', label: 'Online', dot: 'bg-ok' },
    offline: { variant: 'crit', label: 'Offline', dot: 'bg-crit' },
    unknown: { variant: 'neutral', label: 'Unknown', dot: 'bg-ink-faint' },
  }
  const cfg = map[status] || map.unknown
  return (
    <Badge variant={cfg.variant}>
      <span className={cn('h-1.5 w-1.5 rounded-full transition-colors duration-300', cfg.dot)} aria-hidden="true" />
      {cfg.label}
    </Badge>
  )
}

export function IncidentStatusBadge({ status }: { status: string }) {
  const map: Record<string, { variant: 'crit' | 'warn' | 'ok'; label: string }> = {
    open: { variant: 'crit', label: 'Open' },
    acknowledged: { variant: 'warn', label: 'Acknowledged' },
    resolved: { variant: 'ok', label: 'Resolved' },
  }
  const cfg = map[status] || { variant: 'ok', label: status }
  return <Badge variant={cfg.variant}>{cfg.label}</Badge>
}

export function LiveIndicator({ status }: { status: StreamStatus }) {
  const cfg: Record<StreamStatus, { dot: string; label: string; text: string }> = {
    connected: { dot: 'bg-ok animate-atelier-live-dot', label: 'Live', text: 'text-ok' },
    connecting: { dot: 'bg-info animate-pulse', label: 'Connecting', text: 'text-info' },
    reconnecting: { dot: 'bg-warn animate-pulse', label: 'Reconnecting', text: 'text-warn' },
    offline: { dot: 'bg-ink-faint', label: 'Offline', text: 'text-ink-faint' },
  }
  const c = cfg[status]
  return (
    <span
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-2 rounded-pill border border-line bg-surface/75 px-3 py-1 text-xs font-medium backdrop-blur-md"
    >
      <span className={cn('h-2 w-2 rounded-full', c.dot)} aria-hidden="true" />
      <span className={c.text}>{c.label}</span>
    </span>
  )
}

/**
 * Controlled numeric count-up ONLY on initial render (respects prefers-reduced-motion,
 * never re-animates repeatedly during live SSE updates).
 */
function AnimatedMetricValue({ value }: { value: string | number }) {
  const isPureNumber = typeof value === 'number' && Number.isFinite(value)
  const hasAnimatedRef = useRef(false)
  const [display, setDisplay] = useState<number>(isPureNumber ? 0 : 0)

  useEffect(() => {
    if (!isPureNumber) return
    const reduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduced || hasAnimatedRef.current) {
      setDisplay(value)
      hasAnimatedRef.current = true
      return
    }
    hasAnimatedRef.current = true
    const start = performance.now()
    const duration = 380
    let raf = 0
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - t, 3)
      setDisplay(Math.round(value * eased))
      if (t < 1) raf = requestAnimationFrame(tick)
      else setDisplay(value)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [value, isPureNumber])

  if (!isPureNumber) return <>{value}</>
  return <>{display.toLocaleString()}</>
}

export function MetricCard({
  label,
  value,
  sublabel,
  icon,
  tone = 'default',
  delayClass,
}: {
  label: string
  value: string | number
  sublabel?: string
  icon?: ReactNode
  tone?: 'default' | 'ok' | 'warn' | 'crit' | 'accent'
  delayClass?: string
}) {
  const toneCls: Record<string, string> = {
    default: 'text-ink',
    ok: 'text-ok',
    warn: 'text-warn',
    crit: 'text-crit',
    accent: 'text-accent-ink',
  }
  return (
    <div
      className={cn(
        'ops-card-interactive atelier-sheen p-4 sm:p-5 flex flex-col gap-2 animate-atelier-up',
        delayClass,
      )}
    >
      <div className="relative z-10 flex items-center justify-between gap-2 text-[11px] font-medium uppercase tracking-[0.05em] text-ink-faint">
        <span className="min-w-0 leading-tight">{label}</span>
        {icon && (
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control border border-line/80 bg-elevated/80 text-accent-ink">
            {icon}
          </span>
        )}
      </div>
      <div className={cn('relative z-10 text-2xl sm:text-[28px] font-semibold leading-none tracking-[-0.03em] tabular-nums', toneCls[tone])}>
        <AnimatedMetricValue value={value} />
      </div>
      {sublabel && (
        <div className="relative z-10 text-[11px] text-ink-muted truncate">{sublabel}</div>
      )}
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-card bg-subtle/60', className)} />
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: ReactNode
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center justify-center py-12 px-4 text-center animate-atelier-fade">
      {icon && (
        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl border border-line bg-elevated text-ink-faint">
          {icon}
        </div>
      )}
      <p className="text-sm font-semibold text-ink">{title}</p>
      <p className="mt-1 text-xs text-ink-muted max-w-sm leading-relaxed">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div
      role="alert"
      className="ops-card border-crit/35 bg-crit/10 p-4 flex flex-wrap items-center justify-between gap-4 animate-atelier-scale"
    >
      <div className="flex items-center gap-2.5 text-sm text-crit">
        <AlertCircle className="h-4 w-4 shrink-0" />
        <span>{message}</span>
      </div>
      {onRetry && (
        <button onClick={onRetry} className="ops-btn-secondary text-xs py-1.5 px-3">
          <RefreshCw className="h-3.5 w-3.5" /> Retry
        </button>
      )}
    </div>
  )
}

export function Modal({
  open,
  onClose,
  title,
  children,
  maxWidth = 'max-w-lg',
}: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  maxWidth?: string
}) {
  if (!open) return null
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm animate-atelier-fade"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className={cn('atelier-glass-strong w-full rounded-2xl overflow-hidden animate-atelier-scale', maxWidth)}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-4">
          <h3 className="text-sm font-semibold tracking-tight text-ink">{title}</h3>
          <button
            onClick={onClose}
            className="rounded-control p-1.5 text-ink-muted hover:bg-subtle hover:text-ink transition-colors"
            aria-label="Close dialog"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-5 max-h-[80vh] overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

export function ToastContainer() {
  const toasts = useAppStore((s) => s.toasts)
  const removeToast = useAppStore((s) => s.removeToast)
  if (!toasts.length) return null

  return (
    <div
      className="fixed bottom-4 right-4 z-50 flex flex-col gap-2.5 w-80 max-w-[92vw]"
      aria-live="polite"
      aria-atomic="false"
    >
      {toasts.map((t) => {
        const icon =
          t.type === 'success' ? (
            <CheckCircle2 className="h-4 w-4 text-ok shrink-0 mt-0.5" />
          ) : t.type === 'error' ? (
            <AlertCircle className="h-4 w-4 text-crit shrink-0 mt-0.5" />
          ) : t.type === 'warning' ? (
            <AlertTriangle className="h-4 w-4 text-warn shrink-0 mt-0.5" />
          ) : (
            <Info className="h-4 w-4 text-info shrink-0 mt-0.5" />
          )
        return (
          <div
            key={t.id}
            role="status"
            className="atelier-glass-strong rounded-card p-3.5 flex items-start gap-2.5 text-xs animate-atelier-up"
          >
            {icon}
            <div className="flex-1 min-w-0">
              <p className="font-semibold text-ink">{t.title}</p>
              {t.description && <p className="text-ink-muted mt-0.5 truncate">{t.description}</p>}
            </div>
            <button
              onClick={() => removeToast(t.id)}
              className="text-ink-faint hover:text-ink transition-colors"
              aria-label="Dismiss notification"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )
      })}
    </div>
  )
}

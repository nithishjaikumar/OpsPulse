import type { ReactNode } from 'react'
import { AlertCircle, CheckCircle2, Info, X, AlertTriangle, RefreshCw } from 'lucide-react'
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
    neutral: 'bg-subtle text-ink-muted border-line',
    ok: 'bg-ok/15 text-ok border-ok/30',
    warn: 'bg-warn/15 text-warn border-warn/30',
    crit: 'bg-crit/15 text-crit border-crit/30',
    info: 'bg-info/15 text-info border-info/30',
    accent: 'bg-accent-soft text-accent border-accent/30',
  }
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap',
        styles[variant],
        className,
      )}
    >
      {children}
    </span>
  )
}

export function SeverityBadge({ severity }: { severity: string }) {
  const v = severity === 'critical' ? 'crit' : severity === 'warning' ? 'warn' : 'info'
  return <Badge variant={v}>{severity.toUpperCase()}</Badge>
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
      <span className={cn('h-1.5 w-1.5 rounded-full', cfg.dot)} />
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
    connected: { dot: 'bg-ok', label: 'Live', text: 'text-ok' },
    connecting: { dot: 'bg-info animate-pulse', label: 'Connecting', text: 'text-info' },
    reconnecting: { dot: 'bg-warn animate-pulse', label: 'Reconnecting', text: 'text-warn' },
    offline: { dot: 'bg-ink-faint', label: 'Offline', text: 'text-ink-faint' },
  }
  const c = cfg[status]
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-elevated px-2.5 py-1 text-xs font-medium">
      <span className={cn('h-2 w-2 rounded-full', c.dot)} />
      <span className={c.text}>{c.label}</span>
    </span>
  )
}

export function MetricCard({
  label,
  value,
  sublabel,
  icon,
  tone = 'default',
}: {
  label: string
  value: string | number
  sublabel?: string
  icon?: ReactNode
  tone?: 'default' | 'ok' | 'warn' | 'crit' | 'accent'
}) {
  const toneCls: Record<string, string> = {
    default: 'text-ink',
    ok: 'text-ok',
    warn: 'text-warn',
    crit: 'text-crit',
    accent: 'text-accent',
  }
  return (
    <div className="ops-card p-4 flex flex-col gap-1.5">
      <div className="flex items-center justify-between text-xs font-medium text-ink-muted">
        <span>{label}</span>
        {icon && <span className="text-ink-faint">{icon}</span>}
      </div>
      <div className={cn('text-2xl font-semibold tracking-tight tabular-nums', toneCls[tone])}>
        {value}
      </div>
      {sublabel && <div className="text-[11px] text-ink-faint truncate">{sublabel}</div>}
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-control bg-subtle', className)} />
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
    <div className="flex flex-col items-center justify-center py-12 px-4 text-center">
      {icon && <div className="mb-3 text-ink-faint">{icon}</div>}
      <p className="text-sm font-medium text-ink">{title}</p>
      <p className="mt-1 text-xs text-ink-muted max-w-sm">{description}</p>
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
    <div className="ops-card border-crit/30 bg-crit/5 p-4 flex items-center justify-between gap-4">
      <div className="flex items-center gap-2.5 text-sm text-crit">
        <AlertCircle className="h-4 w-4 shrink-0" />
        <span>{message}</span>
      </div>
      {onRetry && (
        <button onClick={onRetry} className="ops-btn-secondary text-xs py-1.5 px-2.5">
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className={cn('ops-card w-full shadow-2xl overflow-hidden', maxWidth)}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <h3 className="text-sm font-semibold text-ink">{title}</h3>
          <button
            onClick={onClose}
            className="rounded-control p-1 text-ink-muted hover:bg-subtle hover:text-ink"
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
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 w-80 max-w-[92vw]">
      {toasts.map((t) => {
        const icon =
          t.type === 'success' ? (
            <CheckCircle2 className="h-4 w-4 text-ok shrink-0" />
          ) : t.type === 'error' ? (
            <AlertCircle className="h-4 w-4 text-crit shrink-0" />
          ) : t.type === 'warning' ? (
            <AlertTriangle className="h-4 w-4 text-warn shrink-0" />
          ) : (
            <Info className="h-4 w-4 text-info shrink-0" />
          )
        return (
          <div
            key={t.id}
            className="ops-card p-3 shadow-xl border-line-strong flex items-start gap-2.5 text-xs"
          >
            {icon}
            <div className="flex-1 min-w-0">
              <p className="font-medium text-ink">{t.title}</p>
              {t.description && <p className="text-ink-muted mt-0.5 truncate">{t.description}</p>}
            </div>
            <button
              onClick={() => removeToast(t.id)}
              className="text-ink-faint hover:text-ink"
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

import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { CheckCircle2, Clock, CircleSlash, AlertCircle, X, ExternalLink } from 'lucide-react'
import { apiFetch } from '@/api/client'
import type { EventJourney } from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import { Badge, Skeleton } from '@/components/ui'

export function EventJourneyDrawer({
  eventRowId,
  onClose,
}: {
  eventRowId: string | null
  onClose: () => void
}) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['event-journey', eventRowId],
    queryFn: () => apiFetch<EventJourney>(`/api/v1/events/${eventRowId}/journey`),
    enabled: Boolean(eventRowId),
  })

  if (!eventRowId) return null

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/45 backdrop-blur-sm animate-atelier-fade"
      role="dialog"
      aria-modal="true"
      aria-label="Event journey and rule trace"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl h-full atelier-glass-strong border-l border-line flex flex-col animate-atelier-scale"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <div>
            <h3 className="text-sm font-semibold text-ink">Event Journey & Rule Trace</h3>
            <p className="text-[11px] font-mono text-ink-faint truncate max-w-sm">
              {data?.event.event_id || eventRowId}
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-control p-1 text-ink-muted hover:bg-subtle hover:text-ink"
            aria-label="Close journey drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {isLoading && (
            <div className="space-y-3">
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-48 w-full" />
            </div>
          )}

          {isError && (
            <div className="ops-card border-crit/30 bg-crit/5 p-3 text-xs text-crit">
              {(error as Error).message}
            </div>
          )}

          {data && (
            <>
              <div className="ops-card p-3.5 space-y-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="accent">{data.event.event_type}</Badge>
                  <Badge variant={data.event.processing_status === 'processed' ? 'ok' : data.event.processing_status === 'dead_letter' ? 'crit' : 'warn'}>
                    {data.event.processing_status}
                  </Badge>
                  {data.event.is_delayed && <Badge variant="warn">Delayed</Badge>}
                  {data.event.is_buffered_replay && <Badge variant="info">Buffered Replay</Badge>}
                </div>
                <div className="grid grid-cols-2 gap-2 pt-1 text-[11px] text-ink-muted">
                  <div>
                    <span className="text-ink-faint">Device:</span>{' '}
                    <span className="font-mono text-ink">{data.event.device_id}</span>
                  </div>
                  <div>
                    <span className="text-ink-faint">Worker:</span>{' '}
                    <span className="font-mono text-ink">{data.job_worker_id || '—'}</span>
                  </div>
                  <div>
                    <span className="text-ink-faint">Job Status:</span>{' '}
                    <span className="text-ink">{data.job_status || '—'} (attempts: {data.job_attempts ?? 0})</span>
                  </div>
                  <div>
                    <span className="text-ink-faint">Corr ID:</span>{' '}
                    <span className="font-mono text-ink truncate">{data.event.correlation_id.slice(0, 12)}</span>
                  </div>
                </div>
                <pre className="mt-2 rounded-control bg-canvas border border-line p-2.5 text-[11px] font-mono text-ink overflow-x-auto">
                  {JSON.stringify(data.event.payload, null, 2)}
                </pre>
              </div>

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-faint mb-3">
                  Processing Lifecycle
                </h4>
                <div className="space-y-2.5">
                  {data.stages.map((s, idx) => {
                    const icon =
                      s.status === 'completed' ? (
                        <CheckCircle2 className="h-4 w-4 text-ok shrink-0" />
                      ) : s.status === 'failed' ? (
                        <AlertCircle className="h-4 w-4 text-crit shrink-0" />
                      ) : s.status === 'pending' ? (
                        <Clock className="h-4 w-4 text-warn shrink-0" />
                      ) : (
                        <CircleSlash className="h-4 w-4 text-ink-faint shrink-0" />
                      )
                    return (
                      <div key={idx} className="flex items-start gap-2.5 rounded-control border border-line bg-elevated p-2.5 text-xs">
                        {icon}
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-ink">{s.stage}</span>
                            {s.duration_ms !== null && (
                              <span className="font-mono text-[10px] text-ink-faint">{s.duration_ms}ms</span>
                            )}
                          </div>
                          <p className="text-[11px] text-ink-muted mt-0.5">{s.detail}</p>
                          {s.timestamp && (
                            <p className="text-[10px] font-mono text-ink-faint mt-0.5">
                              {formatLocalTime(s.timestamp)}
                            </p>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-faint mb-2.5">
                  Explainable Rule Evaluations ({data.evaluations.length})
                </h4>
                {data.evaluations.length === 0 ? (
                  <p className="text-xs text-ink-faint">No rule evaluations recorded for this event yet.</p>
                ) : (
                  <div className="space-y-2">
                    {data.evaluations.map((ev) => (
                      <div key={ev.id} className="rounded-control border border-line bg-elevated p-3 text-xs space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium text-ink">
                            {ev.rule_name || 'Rule'} <span className="text-ink-faint">v{ev.rule_version}</span>
                          </span>
                          <Badge variant={ev.matched ? 'crit' : 'neutral'}>
                            {ev.matched ? 'MATCHED' : 'NO MATCH'}
                          </Badge>
                        </div>
                        <p className="font-mono text-[11px] text-ink-muted">
                          Condition: {ev.expected_condition} | Actual: {JSON.stringify(ev.actual_value)}
                        </p>
                        <p className="text-[11px] text-ink-muted">{ev.reason}</p>
                        <div className="flex items-center justify-between text-[10px] text-ink-faint pt-0.5">
                          <span>Action: {ev.action_taken}</span>
                          {ev.incident_id && (
                            <Link
                              to={`/incidents/${ev.incident_id}`}
                              onClick={onClose}
                              className="inline-flex items-center gap-1 text-accent hover:underline"
                            >
                              View Incident <ExternalLink className="h-3 w-3" />
                            </Link>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

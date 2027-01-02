import { useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CheckCircle2, Eye, Lock } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type {
  ActivityLog,
  Incident,
  NotificationOutboxItem,
  OpsEvent,
  RuleEvaluation,
} from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import {
  Badge,
  ErrorState,
  IncidentStatusBadge,
  SeverityBadge,
  Skeleton,
} from '@/components/ui'

export default function IncidentDetailPage() {
  const { incidentId } = useParams<{ incidentId: string }>()
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const [notes, setNotes] = useState('')

  const q = useQuery({
    queryKey: ['incident', incidentId],
    queryFn: () =>
      apiFetch<{
        incident: Incident
        events: OpsEvent[]
        timeline: ActivityLog[]
        evaluations: RuleEvaluation[]
        notifications: NotificationOutboxItem[]
      }>(`/api/v1/incidents/${incidentId}`),
    enabled: Boolean(incidentId),
  })

  const ackMut = useMutation({
    mutationFn: () => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<Incident>(`/api/v1/incidents/${incidentId}/acknowledge`, {
        method: 'POST',
        body: JSON.stringify({ notes }),
      })
    },
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: ['incident', incidentId] })
      const prev = qc.getQueryData<{ incident: Incident } & Record<string, unknown>>(['incident', incidentId])
      if (prev?.incident) {
        qc.setQueryData(['incident', incidentId], {
          ...prev,
          incident: {
            ...prev.incident,
            status: 'acknowledged',
            acknowledged_at: new Date().toISOString(),
            acknowledged_by_name: operator?.full_name ?? prev.incident.acknowledged_by_name,
          },
        })
      }
      addToast({
        id: `inc-ack-${incidentId}`,
        type: 'info',
        title: 'Acknowledging incident…',
        description: 'Syncing with server...',
      })
      return { prev }
    },
    onSuccess: (authoritative) => {
      qc.setQueryData<{ incident: Incident } & Record<string, unknown>>(['incident', incidentId], (old) =>
        old ? { ...old, incident: authoritative } : old,
      )
      qc.invalidateQueries({ queryKey: ['incidents'], refetchType: 'active' })
      qc.invalidateQueries({ queryKey: ['metrics'], refetchType: 'active' })
      addToast({ id: `inc-ack-${incidentId}`, type: 'success', title: 'Incident acknowledged' })
    },
    onError: (err, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(['incident', incidentId], ctx.prev)
      addToast({
        id: `inc-ack-${incidentId}`,
        type: 'error',
        title: 'Acknowledge failed',
        description: err instanceof Error ? err.message : 'Unable to acknowledge incident.',
      })
    },
  })

  const resMut = useMutation({
    mutationFn: () => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<Incident>(`/api/v1/incidents/${incidentId}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ notes }),
      })
    },
    onMutate: async () => {
      await qc.cancelQueries({ queryKey: ['incident', incidentId] })
      const prev = qc.getQueryData<{ incident: Incident } & Record<string, unknown>>(['incident', incidentId])
      if (prev?.incident) {
        qc.setQueryData(['incident', incidentId], {
          ...prev,
          incident: {
            ...prev.incident,
            status: 'resolved',
            resolved_at: new Date().toISOString(),
            resolved_by_name: operator?.full_name ?? prev.incident.resolved_by_name,
            resolution_notes: notes || prev.incident.resolution_notes,
          },
        })
      }
      addToast({
        id: `inc-res-${incidentId}`,
        type: 'info',
        title: 'Resolving incident…',
        description: 'Syncing with server...',
      })
      return { prev }
    },
    onSuccess: (authoritative) => {
      qc.setQueryData<{ incident: Incident } & Record<string, unknown>>(['incident', incidentId], (old) =>
        old ? { ...old, incident: authoritative } : old,
      )
      qc.invalidateQueries({ queryKey: ['incidents'], refetchType: 'active' })
      qc.invalidateQueries({ queryKey: ['metrics'], refetchType: 'active' })
      setNotes('')
      addToast({ id: `inc-res-${incidentId}`, type: 'success', title: 'Incident resolved' })
    },
    onError: (err, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(['incident', incidentId], ctx.prev)
      addToast({
        id: `inc-res-${incidentId}`,
        type: 'error',
        title: 'Resolve failed',
        description: err instanceof Error ? err.message : 'Unable to resolve incident.',
      })
    },
  })

  if (q.isError) return <ErrorState message={(q.error as Error).message} onRetry={() => q.refetch()} />
  if (q.isLoading || !q.data) return <Skeleton className="h-96" />

  const { incident: inc, events, timeline, evaluations, notifications } = q.data

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Link to="/incidents" className="inline-flex items-center gap-1 text-xs text-ink-muted hover:text-ink">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Incidents
          </Link>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold text-ink">{inc.title}</h2>
            <SeverityBadge severity={inc.severity} />
            <IncidentStatusBadge status={inc.status} />
            {inc.is_historical && <Badge variant="info">Historical</Badge>}
          </div>
          <p className="text-xs text-ink-muted">{inc.description}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!writable && (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" /> Read-only ({operator?.role})
            </Badge>
          )}
          {inc.status === 'open' && (
            <button
              type="button"
              aria-busy={ackMut.isPending}
              onClick={() => {
                if (writable && !ackMut.isPending) ackMut.mutate()
              }}
              disabled={!writable}
              title={writable ? undefined : WRITE_ROLE_TOOLTIP}
              className={`ops-btn-secondary text-xs ${
                ackMut.isPending ? 'cursor-progress opacity-75' : writable ? 'cursor-pointer' : ''
              }`}
            >
              <Eye className="h-3.5 w-3.5" /> {ackMut.isPending ? 'Acknowledging...' : 'Acknowledge'}
            </button>
          )}
          {inc.status !== 'resolved' && (
            <button
              type="button"
              aria-busy={resMut.isPending}
              onClick={() => {
                if (writable && !resMut.isPending) resMut.mutate()
              }}
              disabled={!writable}
              title={writable ? undefined : WRITE_ROLE_TOOLTIP}
              className={`ops-btn-primary text-xs ${
                resMut.isPending ? 'cursor-progress opacity-75' : writable ? 'cursor-pointer' : ''
              }`}
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> {resMut.isPending ? 'Resolving...' : 'Resolve'}
            </button>
          )}
        </div>
      </div>

      {/* Metadata */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div className="ops-card p-3">
          <div className="text-ink-faint">Device</div>
          <Link to={`/devices/${encodeURIComponent(inc.device_id)}`} className="font-mono text-accent hover:underline mt-1 block">
            {inc.device_id}
          </Link>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">Occurrences</div>
          <div className="font-mono text-ink text-sm font-semibold mt-1">×{inc.occurrence_count}</div>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">First Occurred</div>
          <div className="font-mono text-ink mt-1">{formatLocalTime(inc.first_occurred_at)}</div>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">Last Occurred</div>
          <div className="font-mono text-ink mt-1">{formatLocalTime(inc.last_occurred_at)}</div>
        </div>
      </div>

      {inc.status !== 'resolved' && (
        <div className="ops-card p-4 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <label className="text-xs font-medium text-ink">Operator Notes (optional)</label>
            {!writable && (
              <span className="text-[11px] text-ink-faint">{WRITE_ROLE_TOOLTIP}</span>
            )}
          </div>
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={2}
            disabled={!writable}
            placeholder={
              writable
                ? 'Record investigation findings or remediation action before acknowledging/resolving...'
                : 'Read-only access — sign in as an Operator or Administrator to record notes and update incident status.'
            }
            className="ops-input text-xs disabled:opacity-65"
          />
        </div>
      )}

      {inc.resolution_notes && (
        <div className="ops-card border-ok/30 bg-ok/5 p-3.5 text-xs">
          <div className="font-medium text-ok mb-0.5">Resolution Notes</div>
          <p className="text-ink-muted">{inc.resolution_notes}</p>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Explainable Rule Evaluations ({evaluations.length})</h3>
          {!evaluations.length ? (
            <p className="text-xs text-ink-faint">No evaluations recorded.</p>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {evaluations.map((ev) => (
                <div key={ev.id} className="rounded-control border border-line bg-elevated p-2.5 text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-ink">{ev.rule_name} v{ev.rule_version}</span>
                    <Badge variant="crit">{ev.action_taken}</Badge>
                  </div>
                  <div className="font-mono text-[11px] text-ink-muted">
                    {ev.expected_condition} | actual={JSON.stringify(ev.actual_value)}
                  </div>
                  <div className="text-[11px] text-ink-faint">{ev.reason}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Incident Timeline & Audit Trail</h3>
          <div className="space-y-2 max-h-72 overflow-y-auto">
            {timeline.map((t) => (
              <div key={t.id} className="rounded-control border border-line bg-elevated p-2.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-ink">{t.action}</span>
                  <span className="text-[10px] text-ink-faint">{formatLocalTime(t.created_at)}</span>
                </div>
                <div className="text-[11px] text-ink-muted mt-0.5">By {t.actor_name}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Associated Events ({events.length})</h3>
          <div className="space-y-1.5 max-h-64 overflow-y-auto">
            {events.map((e) => (
              <div key={e.id} className="rounded-control border border-line bg-elevated px-3 py-2 text-[11px] flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-mono text-ink truncate">{e.event_id}</div>
                  <div className="font-mono text-ink-faint truncate">{JSON.stringify(e.payload)}</div>
                </div>
                <span className="text-ink-faint whitespace-nowrap">{formatLocalTime(e.occurred_at)}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Notification Outbox Delivery ({notifications.length})</h3>
          {!notifications.length ? (
            <p className="text-xs text-ink-faint">No outbox deliveries queued.</p>
          ) : (
            <div className="space-y-2">
              {notifications.map((n) => (
                <div key={n.id} className="rounded-control border border-line bg-elevated p-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-ink">{n.destination}</span>
                    <Badge variant={n.status === 'delivered' ? 'ok' : n.status === 'dead_letter' ? 'crit' : 'warn'}>
                      {n.status}
                    </Badge>
                  </div>
                  <div className="text-[11px] text-ink-faint mt-1">
                    Attempts: {n.attempt_count}/{n.max_attempts}
                    {n.last_error && ` · ${n.last_error}`}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

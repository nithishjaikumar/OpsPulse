import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, Server, Database, Cpu, Lock } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { ADMIN_ROLE_TOOLTIP, canWrite, isAdmin, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { EventJob, SystemHealth, SystemMetrics } from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import { Badge, ErrorState, MetricCard, Skeleton } from '@/components/ui'

export default function SystemHealthPage() {
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const adminAllowed = isAdmin(operator)

  const healthQ = useQuery({
    queryKey: ['health'],
    queryFn: () => apiFetch<SystemHealth>('/api/v1/system/health'),
    refetchInterval: 10_000,
  })
  const metricsQ = useQuery({
    queryKey: ['metrics'],
    queryFn: () => apiFetch<SystemMetrics>('/api/v1/system/metrics'),
    refetchInterval: 10_000,
  })
  const jobsQ = useQuery({
    queryKey: ['system-jobs'],
    queryFn: () => apiFetch<EventJob[]>('/api/v1/system/jobs?limit=40'),
    refetchInterval: 10_000,
  })
  const anomaliesQ = useQuery({
    queryKey: ['anomalies'],
    queryFn: () =>
      apiFetch<{
        anomaly_count: number
        devices_evaluated: number
        items: Array<{
          device_id: string
          status: string
          is_anomaly: boolean
          z_score: number | null
          latest_value: number | null
          baseline_mean: number | null
          reason: string
        }>
      }>('/api/v1/intelligence/anomalies'),
    staleTime: 15_000,
  })

  const retryMut = useMutation({
    mutationFn: (id: string) => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch(`/api/v1/system/jobs/${id}/retry`, { method: 'POST' })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['system-jobs'] })
      qc.invalidateQueries({ queryKey: ['health'] })
      addToast({ type: 'success', title: 'Job re-queued for retry' })
    },
  })

  const modeMut = useMutation({
    mutationFn: (mode: string) => {
      if (!adminAllowed) throw new Error(ADMIN_ROLE_TOOLTIP)
      return apiFetch('/api/v1/system/settings/notification-mode', {
        method: 'PUT',
        body: JSON.stringify({ mode }),
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['health'] })
      addToast({ type: 'info', title: 'Notification delivery mode updated' })
    },
  })

  if (healthQ.isError) return <ErrorState message={(healthQ.error as Error).message} onRetry={() => healthQ.refetch()} />

  const h = healthQ.data
  const m = metricsQ.data

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">System Health & Queue Diagnostics</h2>
          <p className="text-xs text-ink-muted">
            Live database status, background worker heartbeats, processing queue, and DLQ inspection.
          </p>
        </div>
        {h && (
          <Badge variant={h.status === 'healthy' ? 'ok' : h.status === 'degraded' ? 'warn' : 'crit'}>
            OVERALL: {h.status.toUpperCase()}
          </Badge>
        )}
      </div>

      {!h || !m ? (
        <Skeleton className="h-32" />
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <MetricCard
            label="Database"
            value={h.database.status}
            sublabel="PostgreSQL 16 (asyncpg pool)"
            tone={h.database.status === 'healthy' ? 'ok' : 'crit'}
            icon={<Database className="h-4 w-4" />}
          />
          <MetricCard
            label="Queue Depth"
            value={m.queue.depth}
            sublabel={`Oldest age: ${m.queue.oldest_pending_age_seconds}s · Retries: ${m.queue.retry_scheduled}`}
            tone={m.queue.depth > 50 ? 'warn' : 'default'}
            icon={<Server className="h-4 w-4" />}
          />
          <MetricCard
            label="Dead-Letter Jobs"
            value={m.queue.dead_letter}
            sublabel={`Notif failures: ${m.notifications.failures}`}
            tone={m.queue.dead_letter > 0 ? 'crit' : 'ok'}
            icon={<Cpu className="h-4 w-4" />}
          />
          <MetricCard
            label="API / Ingest p95"
            value={`${m.process.ingest_latency_p95_ms}ms`}
            sublabel={`API p95: ${m.process.api_latency_p95_ms}ms · Dedup: ${m.process.process_duplicate_events}`}
          />
        </div>
      )}

      {/* Notification delivery control */}
      {h && (
        <div className="ops-card p-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-ink">Notification Delivery Adapter</h3>
            <p className="text-xs text-ink-muted">
              Switch between local in-app delivery, Mailpit SMTP, or simulated outage to verify outbox retry behaviour.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {!adminAllowed && (
              <Badge variant="neutral">
                <Lock className="h-3 w-3" aria-hidden="true" /> Admin only
              </Badge>
            )}
            {(['in_app_only', 'smtp', 'simulate_failure'] as const).map((mode) => (
              <button
                key={mode}
                onClick={() => adminAllowed && modeMut.mutate(mode)}
                disabled={!adminAllowed || modeMut.isPending}
                title={adminAllowed ? undefined : ADMIN_ROLE_TOOLTIP}
                className={
                  h.notification_delivery_mode === mode
                    ? 'ops-btn-primary text-xs py-1.5 px-3'
                    : 'ops-btn-secondary text-xs py-1.5 px-3'
                }
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Worker Heartbeats */}
      <div className="ops-card overflow-hidden">
        <div className="border-b border-line px-4 py-3 text-sm font-semibold text-ink">
          Background Worker Heartbeats
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-line bg-elevated text-[11px] uppercase text-ink-faint">
              <tr>
                <th className="px-4 py-2">Worker ID</th>
                <th className="px-4 py-2">Type</th>
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2">Processed</th>
                <th className="px-4 py-2">Failed</th>
                <th className="px-4 py-2">Heartbeat Age</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {!h?.workers.length ? (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-ink-faint">
                    No worker heartbeats recorded. Start the worker process to claim queued jobs.
                  </td>
                </tr>
              ) : (
                h.workers.map((w) => (
                  <tr key={w.worker_id}>
                    <td className="px-4 py-2.5 font-mono text-ink">{w.worker_id}</td>
                    <td className="px-4 py-2.5"><Badge variant="neutral">{w.worker_type}</Badge></td>
                    <td className="px-4 py-2.5">
                      <Badge variant={w.status === 'running' && w.age_seconds < 20 ? 'ok' : 'warn'}>
                        {w.age_seconds >= 20 ? 'stale' : w.status}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-ink">{w.jobs_processed}</td>
                    <td className="px-4 py-2.5 font-mono text-ink-muted">{w.jobs_failed}</td>
                    <td className="px-4 py-2.5 font-mono text-ink-muted">{w.age_seconds}s</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Explainable Statistical Anomaly Detection */}
      {anomaliesQ.data && (
        <div className="ops-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
            <div>
              <span className="text-sm font-semibold text-ink">Explainable Telemetry Anomaly Detection</span>
              <span className="ml-2 text-[11px] text-ink-faint">Rolling z-score baseline (separate from deterministic rules)</span>
            </div>
            <Badge variant={anomaliesQ.data.anomaly_count > 0 ? 'warn' : 'ok'}>
              {anomaliesQ.data.anomaly_count} anomaly / {anomaliesQ.data.devices_evaluated} devices
            </Badge>
          </div>
          <div className="divide-y divide-line max-h-60 overflow-y-auto text-xs">
            {anomaliesQ.data.items.slice(0, 12).map((a) => (
              <div key={a.device_id} className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <span className="font-mono font-medium text-ink">{a.device_id}</span>
                  <span className="ml-2 text-[11px] text-ink-muted">{a.reason}</span>
                </div>
                <Badge variant={a.is_anomaly ? 'warn' : a.status === 'insufficient_data' ? 'neutral' : 'ok'}>
                  {a.is_anomaly ? `z=${a.z_score}σ ANOMALY` : a.status === 'insufficient_data' ? 'insufficient data' : `z=${a.z_score}σ normal`}
                </Badge>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Queue / DLQ jobs */}
      <div className="ops-card overflow-hidden">
        <div className="border-b border-line px-4 py-3 text-sm font-semibold text-ink">
          Recent Event Processing Jobs & Dead-Letter Queue
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-line bg-elevated text-[11px] uppercase text-ink-faint">
              <tr>
                <th className="px-4 py-2">Event ID</th>
                <th className="px-4 py-2">Device</th>
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2">Attempts</th>
                <th className="px-4 py-2">Worker / Token</th>
                <th className="px-4 py-2">Updated</th>
                <th className="px-4 py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(jobsQ.data || []).map((j) => (
                <tr key={j.id}>
                  <td className="px-4 py-2 font-mono text-[11px] text-ink max-w-[160px] truncate">{j.event_id}</td>
                  <td className="px-4 py-2 font-mono text-[11px] text-ink-secondary">{j.device_id}</td>
                  <td className="px-4 py-2">
                    <Badge variant={j.status === 'completed' ? 'ok' : j.status === 'dead_letter' ? 'crit' : 'warn'}>
                      {j.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-2 font-mono">{j.attempt_count}/{j.max_attempts}</td>
                  <td className="px-4 py-2 font-mono text-[11px] text-ink-faint">
                    {j.worker_id || '—'} (#{j.lease_token})
                  </td>
                  <td className="px-4 py-2 text-[11px] text-ink-faint whitespace-nowrap">
                    {formatLocalTime(j.completed_at || j.created_at)}
                  </td>
                  <td className="px-4 py-2 text-right">
                    {(j.status === 'dead_letter' || j.status === 'retry_scheduled') && (
                      <button
                        onClick={() => writable && retryMut.mutate(j.id)}
                        disabled={!writable || retryMut.isPending}
                        title={writable ? undefined : WRITE_ROLE_TOOLTIP}
                        className="ops-btn-secondary py-1 px-2 text-[11px]"
                      >
                        <RotateCcw className="h-3 w-3" /> Retry
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

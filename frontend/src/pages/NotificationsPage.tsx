import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { CheckCheck, RotateCcw, Bell, Lock } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { NotificationItem, NotificationOutboxItem } from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import { Badge, EmptyState, SeverityBadge, Skeleton } from '@/components/ui'

export default function NotificationsPage() {
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const [tab, setTab] = useState<'inbox' | 'outbox'>('inbox')

  const inboxQ = useQuery({
    queryKey: ['notifications'],
    queryFn: () => apiFetch<NotificationItem[]>('/api/v1/notifications?limit=60'),
  })
  const outboxQ = useQuery({
    queryKey: ['outbox'],
    queryFn: () => apiFetch<NotificationOutboxItem[]>('/api/v1/notifications/outbox?limit=60'),
  })

  const markReadMut = useMutation({
    mutationFn: (id: string) => apiFetch(`/api/v1/notifications/${id}/read`, { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['notifications'] })
      qc.invalidateQueries({ queryKey: ['unread'] })
    },
  })

  const markAllMut = useMutation({
    mutationFn: () => apiFetch('/api/v1/notifications/read-all', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['notifications'] })
      qc.invalidateQueries({ queryKey: ['unread'] })
      addToast({ type: 'success', title: 'All notifications marked read' })
    },
  })

  const retryMut = useMutation({
    mutationFn: (id: string) => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch(`/api/v1/notifications/outbox/${id}/retry`, { method: 'POST' })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['outbox'] })
      addToast({ type: 'info', title: 'Outbox item re-queued for delivery' })
    },
  })

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Notification Center</h2>
          <p className="text-xs text-ink-muted">
            In-app operator alerts backed by an atomic persistent notification outbox.
          </p>
        </div>
        <button onClick={() => markAllMut.mutate()} className="ops-btn-secondary text-xs">
          <CheckCheck className="h-3.5 w-3.5" /> Mark All Read
        </button>
      </div>

      <div className="flex items-center gap-1 rounded-control bg-surface p-1 border border-line w-fit">
        <button
          onClick={() => setTab('inbox')}
          className={`px-3 py-1.5 text-xs font-medium rounded-control ${tab === 'inbox' ? 'bg-accent text-white' : 'text-ink-muted hover:text-ink'}`}
        >
          Inbox ({inboxQ.data?.length ?? 0})
        </button>
        <button
          onClick={() => setTab('outbox')}
          className={`px-3 py-1.5 text-xs font-medium rounded-control ${tab === 'outbox' ? 'bg-accent text-white' : 'text-ink-muted hover:text-ink'}`}
        >
          Delivery Outbox ({outboxQ.data?.length ?? 0})
        </button>
      </div>

      {tab === 'inbox' && (
        <div className="ops-card divide-y divide-line">
          {inboxQ.isLoading ? (
            <div className="p-4 space-y-2"><Skeleton className="h-14" /><Skeleton className="h-14" /></div>
          ) : !inboxQ.data?.length ? (
            <EmptyState icon={<Bell className="h-8 w-8" />} title="No notifications yet" description="Incident alerts will appear here automatically." />
          ) : (
            inboxQ.data.map((n) => (
              <div key={n.id} className={`p-4 flex flex-wrap items-start justify-between gap-3 ${!n.is_read ? 'bg-accent-soft/20' : ''}`}>
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <SeverityBadge severity={n.severity} />
                    <span className="text-xs font-semibold text-ink">{n.title}</span>
                    {!n.is_read && <span className="h-2 w-2 rounded-full bg-accent" />}
                  </div>
                  <p className="text-xs text-ink-muted">{n.message}</p>
                  <div className="flex items-center gap-3 text-[11px] text-ink-faint">
                    <span>{formatLocalTime(n.created_at)}</span>
                    {n.incident_id && (
                      <Link to={`/incidents/${n.incident_id}`} className="text-accent hover:underline">
                        Open incident →
                      </Link>
                    )}
                  </div>
                </div>
                {!n.is_read && (
                  <button onClick={() => markReadMut.mutate(n.id)} className="ops-btn-secondary py-1 px-2.5 text-[11px]">
                    Mark read
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'outbox' && (
        <div className="ops-card overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-line bg-elevated text-[11px] uppercase text-ink-faint">
              <tr>
                <th className="px-4 py-2.5">Title</th>
                <th className="px-4 py-2.5">Destination</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Attempts</th>
                <th className="px-4 py-2.5">Last Error</th>
                <th className="px-4 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(outboxQ.data || []).map((o) => (
                <tr key={o.id}>
                  <td className="px-4 py-2.5 text-ink font-medium">{o.title}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-ink-muted">{o.destination}</td>
                  <td className="px-4 py-2.5">
                    <Badge variant={o.status === 'delivered' ? 'ok' : o.status === 'dead_letter' ? 'crit' : 'warn'}>
                      {o.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-2.5 font-mono">{o.attempt_count}/{o.max_attempts}</td>
                  <td className="px-4 py-2.5 text-[11px] text-ink-faint max-w-xs truncate">{o.last_error || '—'}</td>
                  <td className="px-4 py-2.5 text-right">
                    {(o.status === 'retry_scheduled' || o.status === 'dead_letter') && (
                      writable ? (
                        <button onClick={() => retryMut.mutate(o.id)} className="ops-btn-secondary py-1 px-2 text-[11px]">
                          <RotateCcw className="h-3 w-3" /> Retry
                        </button>
                      ) : (
                        <span
                          title={WRITE_ROLE_TOOLTIP}
                          className="inline-flex items-center gap-1 rounded-control border border-line bg-elevated px-2 py-1 text-[11px] text-ink-faint"
                        >
                          <Lock className="h-3 w-3" aria-hidden="true" /> Read-only
                        </span>
                      )
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

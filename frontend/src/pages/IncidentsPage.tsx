import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Search, Download, CheckCircle2, Eye, AlertTriangle, Lock } from 'lucide-react'
import { apiFetch, getApiBase } from '@/api/client'
import { useDebounce } from '@/hooks/useDebounce'
import { useAppStore } from '@/stores/appStore'
import { canRunCorrelationScan, canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { Incident, Paginated } from '@/types/api'
import { formatRelative } from '@/utils/format'
import {
  Badge,
  EmptyState,
  ErrorState,
  IncidentStatusBadge,
  SeverityBadge,
  Skeleton,
} from '@/components/ui'

export default function IncidentsPage() {
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const accessToken = useAppStore((s) => s.accessToken)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const corrAllowed = canRunCorrelationScan(operator)
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebounce(search, 250)
  const [statusFilter, setStatusFilter] = useState('')
  const [severity, setSeverity] = useState('')
  const [includeHistorical, setIncludeHistorical] = useState(false)
  const [page, setPage] = useState(1)

  const q = useQuery({
    queryKey: ['incidents', debouncedSearch, statusFilter, severity, includeHistorical, page],
    queryFn: () => {
      const p = new URLSearchParams({
        page: String(page),
        page_size: '25',
        include_historical: String(includeHistorical),
      })
      if (debouncedSearch) p.set('search', debouncedSearch)
      if (statusFilter) p.set('status', statusFilter)
      if (severity) p.set('severity', severity)
      return apiFetch<Paginated<Incident>>(`/api/v1/incidents?${p.toString()}`)
    },
    staleTime: 4_000,
  })

  const corrQ = useQuery({
    queryKey: ['incident-correlations'],
    queryFn: () =>
      apiFetch<
        Array<{
          id: string
          title: string
          category: string
          confidence_score: number
          reason: string
          child_count: number
        }>
      >('/api/v1/intelligence/correlations?limit=6'),
    staleTime: 10_000,
  })

  const analyzeCorrMut = useMutation({
    mutationFn: () => {
      if (!corrAllowed) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<{ groups_found: number }>('/api/v1/intelligence/correlations/analyze?window_seconds=300&min_devices=2', {
        method: 'POST',
      })
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['incident-correlations'] })
      addToast({ type: 'info', title: 'Correlation scan complete', description: `${res.groups_found} suspected shared group(s) found.` })
    },
  })

  const [pendingAckIds, setPendingAckIds] = useState<Set<string>>(() => new Set())
  const [pendingResolveIds, setPendingResolveIds] = useState<Set<string>>(() => new Set())

  const patchIncidentCaches = (
    id: string,
    updater: (inc: Incident) => Incident,
  ) => {
    qc.setQueriesData<Paginated<Incident>>({ queryKey: ['incidents'] }, (old) => {
      if (!old?.items) return old
      let changed = false
      const items = old.items.map((row) => {
        if (row.id !== id) return row
        changed = true
        return updater(row)
      })
      return changed ? { ...old, items } : old
    })
    qc.setQueryData<{ incident: Incident } & Record<string, unknown>>(['incident', id], (old) =>
      old?.incident ? { ...old, incident: updater(old.incident) } : old,
    )
  }

  const ackMut = useMutation({
    mutationFn: (id: string) => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<Incident>(`/api/v1/incidents/${id}/acknowledge`, { method: 'POST', body: JSON.stringify({}) })
    },
    onMutate: async (id) => {
      setPendingAckIds((prev) => new Set(prev).add(id))
      await qc.cancelQueries({ queryKey: ['incidents'] })
      const prevLists = qc.getQueriesData<Paginated<Incident>>({ queryKey: ['incidents'] })
      const prevDetail = qc.getQueryData(['incident', id])
      const nowIso = new Date().toISOString()
      patchIncidentCaches(id, (inc) =>
        inc.status === 'open'
          ? {
              ...inc,
              status: 'acknowledged',
              acknowledged_at: nowIso,
              acknowledged_by_name: operator?.full_name ?? inc.acknowledged_by_name,
            }
          : inc,
      )
      addToast({
        id: `inc-ack-${id}`,
        type: 'info',
        title: 'Acknowledging incident…',
        description: 'Syncing with server...',
      })
      return { prevLists, prevDetail }
    },
    onSuccess: (authoritative) => {
      patchIncidentCaches(authoritative.id, () => authoritative)
      qc.invalidateQueries({ queryKey: ['metrics'], refetchType: 'active' })
      addToast({ id: `inc-ack-${authoritative.id}`, type: 'success', title: 'Incident acknowledged' })
    },
    onError: (err, id, ctx) => {
      if (ctx?.prevLists) {
        for (const [key, data] of ctx.prevLists) qc.setQueryData(key, data)
      }
      if (ctx?.prevDetail) qc.setQueryData(['incident', id], ctx.prevDetail)
      addToast({
        id: `inc-ack-${id}`,
        type: 'error',
        title: 'Acknowledge failed',
        description: err instanceof Error ? err.message : 'Unable to acknowledge incident.',
      })
    },
    onSettled: (_data, _err, id) => {
      setPendingAckIds((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    },
  })

  const resMut = useMutation({
    mutationFn: (id: string) => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<Incident>(`/api/v1/incidents/${id}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ notes: 'Resolved from Incident Center.' }),
      })
    },
    onMutate: async (id) => {
      setPendingResolveIds((prev) => new Set(prev).add(id))
      await qc.cancelQueries({ queryKey: ['incidents'] })
      await qc.cancelQueries({ queryKey: ['metrics'] })
      const prevLists = qc.getQueriesData<Paginated<Incident>>({ queryKey: ['incidents'] })
      const prevDetail = qc.getQueryData(['incident', id])
      const prevMetrics = qc.getQueryData<{ incidents: { active: number; critical: number } }>([
        'metrics',
      ])
      const target = prevLists.flatMap(([, d]) => d?.items ?? []).find((r) => r.id === id)
      const nowIso = new Date().toISOString()
      patchIncidentCaches(id, (inc) => ({
        ...inc,
        status: 'resolved',
        resolved_at: nowIso,
        resolved_by_name: operator?.full_name ?? inc.resolved_by_name,
        resolution_notes: 'Resolved from Incident Center.',
      }))
      if (target && target.status !== 'resolved' && prevMetrics?.incidents) {
        qc.setQueryData(['metrics'], {
          ...prevMetrics,
          incidents: {
            ...prevMetrics.incidents,
            active: Math.max(0, prevMetrics.incidents.active - 1),
            critical:
              target.severity === 'critical'
                ? Math.max(0, prevMetrics.incidents.critical - 1)
                : prevMetrics.incidents.critical,
          },
        })
      }
      addToast({
        id: `inc-res-${id}`,
        type: 'info',
        title: 'Resolving incident…',
        description: 'Syncing with server...',
      })
      return { prevLists, prevDetail, prevMetrics }
    },
    onSuccess: (authoritative) => {
      patchIncidentCaches(authoritative.id, () => authoritative)
      qc.invalidateQueries({ queryKey: ['metrics'], refetchType: 'active' })
      qc.invalidateQueries({ queryKey: ['devices'], refetchType: 'active' })
      addToast({ id: `inc-res-${authoritative.id}`, type: 'success', title: 'Incident resolved' })
    },
    onError: (err, id, ctx) => {
      if (ctx?.prevLists) {
        for (const [key, data] of ctx.prevLists) qc.setQueryData(key, data)
      }
      if (ctx?.prevDetail) qc.setQueryData(['incident', id], ctx.prevDetail)
      if (ctx?.prevMetrics) qc.setQueryData(['metrics'], ctx.prevMetrics)
      addToast({
        id: `inc-res-${id}`,
        type: 'error',
        title: 'Resolve failed',
        description: err instanceof Error ? err.message : 'Unable to resolve incident.',
      })
    },
    onSettled: (_data, _err, id) => {
      setPendingResolveIds((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    },
  })

  const handleExport = async () => {
    const res = await fetch(`${getApiBase()}/api/v1/incidents/export?include_historical=true`, {
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
      credentials: 'include',
    })
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'opspulse-incidents.csv'
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Incident Center</h2>
          <p className="text-xs text-ink-muted">
            Correlated active alerts enforced by PostgreSQL partial unique index.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!writable && (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" /> Read-only ({operator?.role})
            </Badge>
          )}
          <button
            onClick={() => corrAllowed && analyzeCorrMut.mutate()}
            disabled={!corrAllowed || analyzeCorrMut.isPending}
            title={corrAllowed ? undefined : 'Requires Demo, Operator, or Administrator role.'}
            className="ops-btn-secondary text-xs"
          >
            {analyzeCorrMut.isPending ? 'Analyzing...' : 'Run Correlation Scan'}
          </button>
          <button onClick={handleExport} className="ops-btn-secondary text-xs">
            <Download className="h-3.5 w-3.5" /> Export CSV
          </button>
        </div>
      </div>

      {!writable && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-control border border-line bg-surface/75 px-3.5 py-2 text-xs text-ink-muted"
        >
          <Lock className="h-3.5 w-3.5 shrink-0 text-ink-faint" aria-hidden="true" />
          <span>
            Viewing in read-only mode. Incident acknowledge and resolve actions require{' '}
            <strong className="font-medium text-ink">Operator</strong> or{' '}
            <strong className="font-medium text-ink">Administrator</strong> permissions.
          </span>
        </div>
      )}

      {/* Suspected Shared-Infrastructure Correlation Groups */}
      {(corrQ.data?.length || 0) > 0 && (
        <div className="ops-card p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-ink">
              Suspected Shared-Infrastructure Correlations ({corrQ.data!.length})
            </span>
            <span className="text-[10px] text-ink-faint">
              Advisory grouping only — individual child incidents remain intact.
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
            {corrQ.data!.slice(0, 6).map((g) => (
              <div key={g.id} className="rounded-control border border-warn/30 bg-warn/5 p-2.5 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink truncate">{g.title}</span>
                  <Badge variant="warn">{Math.round(g.confidence_score * 100)}%</Badge>
                </div>
                <p className="text-[11px] text-ink-muted">{g.reason}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="ops-card p-3 flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-ink-faint" />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            placeholder="Search incident title or device..."
            className="ops-input pl-8 py-1.5 text-xs"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value)
            setPage(1)
          }}
          className="ops-input w-auto py-1.5 text-xs"
        >
          <option value="">All statuses</option>
          <option value="open">Open</option>
          <option value="acknowledged">Acknowledged</option>
          <option value="resolved">Resolved</option>
        </select>
        <select
          value={severity}
          onChange={(e) => {
            setSeverity(e.target.value)
            setPage(1)
          }}
          className="ops-input w-auto py-1.5 text-xs"
        >
          <option value="">All severities</option>
          <option value="critical">Critical</option>
          <option value="warning">Warning</option>
          <option value="info">Info</option>
        </select>
        <label className="flex items-center gap-1.5 text-xs text-ink-muted cursor-pointer">
          <input
            type="checkbox"
            checked={includeHistorical}
            onChange={(e) => {
              setIncludeHistorical(e.target.checked)
              setPage(1)
            }}
          />
          Show historical delayed
        </label>
      </div>

      {q.isError && <ErrorState message={(q.error as Error).message} onRetry={() => q.refetch()} />}

      <div className="ops-card overflow-hidden">
        {q.isLoading ? (
          <div className="p-4 space-y-2">
            {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-11" />)}
          </div>
        ) : !q.data?.items.length ? (
          <EmptyState
            icon={<AlertTriangle className="h-8 w-8 text-ok/70" />}
            title="No incidents found"
            description="No incidents match the selected filters."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-line bg-elevated text-[11px] uppercase tracking-wider text-ink-faint">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Incident</th>
                  <th className="px-4 py-2.5 font-medium">Severity</th>
                  <th className="px-4 py-2.5 font-medium">Status</th>
                  <th className="px-4 py-2.5 font-medium">Count</th>
                  <th className="px-4 py-2.5 font-medium">Last Seen</th>
                  <th className="px-4 py-2.5 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.items.map((inc) => (
                  <tr key={inc.id} className="hover:bg-elevated/60 transition-colors">
                    <td className="px-4 py-3">
                      <Link to={`/incidents/${inc.id}`} className="font-medium text-ink hover:text-accent">
                        {inc.title}
                      </Link>
                      <div className="flex items-center gap-2 text-[11px] text-ink-faint mt-0.5">
                        <span className="font-mono">{inc.device_id}</span>
                        {inc.device_location && <span>· {inc.device_location}</span>}
                        {inc.is_historical && <Badge variant="info">Historical</Badge>}
                      </div>
                    </td>
                    <td className="px-4 py-3"><SeverityBadge severity={inc.severity} /></td>
                    <td className="px-4 py-3"><IncidentStatusBadge status={inc.status} /></td>
                    <td className="px-4 py-3 font-mono text-ink-muted">×{inc.occurrence_count}</td>
                    <td className="px-4 py-3 text-ink-muted whitespace-nowrap">
                      {formatRelative(inc.last_occurred_at)}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                      {!writable && inc.status !== 'resolved' ? (
                        <span
                          title={WRITE_ROLE_TOOLTIP}
                          className="inline-flex items-center gap-1 rounded-control border border-line bg-elevated px-2 py-1 text-[11px] text-ink-faint"
                        >
                          <Lock className="h-3 w-3" aria-hidden="true" /> View only
                        </span>
                      ) : (
                        <>
                          {inc.status === 'open' && (
                            <button
                              type="button"
                              aria-busy={pendingAckIds.has(inc.id)}
                              onClick={() => {
                                if (!pendingAckIds.has(inc.id)) ackMut.mutate(inc.id)
                              }}
                              className={`ops-btn-secondary py-1 px-2 text-[11px] ${
                                pendingAckIds.has(inc.id) ? 'cursor-progress opacity-75' : 'cursor-pointer'
                              }`}
                            >
                              <Eye className="h-3 w-3" /> {pendingAckIds.has(inc.id) ? 'Ack...' : 'Ack'}
                            </button>
                          )}
                          {inc.status !== 'resolved' && (
                            <button
                              type="button"
                              aria-busy={pendingResolveIds.has(inc.id)}
                              onClick={() => {
                                if (!pendingResolveIds.has(inc.id)) resMut.mutate(inc.id)
                              }}
                              className={`ops-btn-primary py-1 px-2 text-[11px] ${
                                pendingResolveIds.has(inc.id) ? 'cursor-progress opacity-75' : 'cursor-pointer'
                              }`}
                            >
                              <CheckCircle2 className="h-3 w-3" /> {pendingResolveIds.has(inc.id) ? 'Resolving...' : 'Resolve'}
                            </button>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {q.data && q.data.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-xs text-ink-muted">
            <span>
              Page {q.data.page} of {q.data.total_pages} ({q.data.total} incidents)
            </span>
            <div className="flex gap-1.5">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="ops-btn-secondary py-1 px-2.5 text-xs"
              >
                Previous
              </button>
              <button
                disabled={page >= q.data.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="ops-btn-secondary py-1 px-2.5 text-xs"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

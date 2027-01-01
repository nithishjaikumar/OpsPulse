import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts'
import {
  Cpu,
  AlertTriangle,
  Activity,
  Server,
  Clock,
  ArrowRight,
  CheckCircle2,
  ShieldAlert,
} from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { ActivityLog, Incident, Paginated, SystemHealth, SystemMetrics } from '@/types/api'
import { formatDuration, formatRelative, formatShortTime } from '@/utils/format'
import {
  Badge,
  ErrorState,
  IncidentStatusBadge,
  MetricCard,
  SeverityBadge,
  Skeleton,
} from '@/components/ui'
import { EventJourneyDrawer } from '@/features/EventJourneyDrawer'

export default function OverviewPage() {
  const liveEvents = useAppStore((s) => s.liveEvents)
  const streamStatus = useAppStore((s) => s.streamStatus)
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null)

  const metricsQ = useQuery({
    queryKey: ['metrics'],
    queryFn: () => apiFetch<SystemMetrics>('/api/v1/system/metrics'),
    refetchInterval: streamStatus === 'connected' ? 15_000 : 10_000,
    staleTime: 5_000,
  })
  const m = metricsQ.data
  // Prioritize primary KPI metrics first on low-CPU free-tier APIs; secondary panels load right after
  const healthQ = useQuery({
    queryKey: ['health'],
    queryFn: () => apiFetch<SystemHealth>('/api/v1/system/health'),
    enabled: Boolean(m),
    staleTime: 10_000,
  })
  const incidentsQ = useQuery({
    queryKey: ['incidents', 'recent-overview'],
    queryFn: () =>
      apiFetch<Paginated<Incident>>('/api/v1/incidents?page=1&page_size=6&status=open,acknowledged'),
    staleTime: 5_000,
  })
  const activityQ = useQuery({
    queryKey: ['activity'],
    queryFn: () => apiFetch<ActivityLog[]>('/api/v1/system/activity?limit=8'),
    enabled: Boolean(m),
    staleTime: 10_000,
  })

  if (metricsQ.isError) {
    return (
      <ErrorState
        message={(metricsQ.error as Error).message}
        onRetry={() => metricsQ.refetch()}
      />
    )
  }

  const h = healthQ.data
  const chartData = (m?.throughput_series || []).map((pt) => ({
    ...pt,
    label: formatShortTime(pt.ts),
  }))

  return (
    <div className="space-y-5 max-w-[1600px] mx-auto">
      {/* KPI Grid */}
      <div className="grid grid-cols-2 lg:grid-cols-4 xl:grid-cols-6 gap-3">
        {metricsQ.isLoading || !m ? (
          Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-24" />)
        ) : (
          <>
            <MetricCard
              label="Total Devices"
              value={m.devices.total}
              sublabel={
                m.devices.unknown > 0
                  ? `${m.devices.online} on · ${m.devices.offline} off · ${m.devices.unknown} unk`
                  : `${m.devices.online} online · ${m.devices.offline} offline`
              }
              icon={<Cpu className="h-4 w-4" />}
            />
            <MetricCard
              label="Fleet Health"
              value={`${m.devices.fleet_health_pct}%`}
              sublabel={`${m.devices.online} reporting healthy`}
              tone={m.devices.fleet_health_pct >= 80 ? 'ok' : m.devices.fleet_health_pct >= 50 ? 'warn' : 'crit'}
              icon={<CheckCircle2 className="h-4 w-4" />}
            />
            <MetricCard
              label="Active Incidents"
              value={m.incidents.active}
              sublabel={`${m.incidents.critical_active} critical`}
              tone={m.incidents.critical_active > 0 ? 'crit' : m.incidents.active > 0 ? 'warn' : 'ok'}
              icon={<AlertTriangle className="h-4 w-4" />}
            />
            <MetricCard
              label="Events Received"
              value={m.events.total_received.toLocaleString()}
              sublabel={`${m.events.received_rate_per_min_5m}/min (5m avg)`}
              icon={<Activity className="h-4 w-4" />}
            />
            <MetricCard
              label="Events Processed"
              value={m.events.total_processed.toLocaleString()}
              sublabel={`Queue depth: ${m.queue.depth} · DLQ: ${m.queue.dead_letter}`}
              tone={m.queue.dead_letter > 0 ? 'crit' : m.queue.depth > 50 ? 'warn' : 'default'}
              icon={<Server className="h-4 w-4" />}
            />
            <MetricCard
              label="MTTA / MTTR"
              value={formatDuration(m.incidents.mtta_seconds)}
              sublabel={`MTTR: ${formatDuration(m.incidents.mttr_seconds)}`}
              icon={<Clock className="h-4 w-4" />}
            />
          </>
        )}
      </div>

      {/* Main row: throughput chart + system health */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="ops-card p-4 xl:col-span-2 flex flex-col">
          <div className="flex flex-wrap items-start justify-between gap-2 mb-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">Event Throughput (Last 60m)</h2>
              <p className="text-[11px] text-ink-faint">
                Received vs. processed events per minute from PostgreSQL
              </p>
            </div>
            {m && (
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-muted">
                <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-[#6366f1]" />Received</span>
                <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-[#10b981]" />Processed</span>
                <span>Ingest p95: <strong className="text-ink font-mono">{m.process.ingest_latency_p95_ms}ms</strong></span>
                <span>Delayed: <strong className="text-warn font-mono">{m.events.total_delayed}</strong></span>
              </div>
            )}
          </div>
          <div className="h-64 w-full">
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-xs text-ink-faint">
                No event buckets in the last 60 minutes. Start the simulator to observe live throughput.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                  <defs>
                    <linearGradient id="recGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6366f1" stopOpacity={0.32} />
                      <stop offset="95%" stopColor="#6366f1" stopOpacity={0.02} />
                    </linearGradient>
                    <linearGradient id="procGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#10b981" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--border-line))" vertical={false} />
                  <XAxis dataKey="label" tick={{ fill: 'rgb(var(--text-secondary))', fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={24} />
                  <YAxis tick={{ fill: 'rgb(var(--text-secondary))', fontSize: 10 }} axisLine={false} tickLine={false} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: 'rgb(var(--bg-elevated))',
                      border: '1px solid rgb(var(--border-strong))',
                      borderRadius: 8,
                      fontSize: 12,
                      color: 'rgb(var(--text-primary))',
                    }}
                  />
                  <Area type="monotone" dataKey="received" name="Received" stroke="#6366f1" strokeDasharray="4 3" fill="url(#recGrad)" strokeWidth={2} />
                  <Area type="monotone" dataKey="processed" name="Processed" stroke="#10b981" fill="url(#procGrad)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        {/* System Health Summary */}
        <div className="ops-card p-4 flex flex-col justify-between gap-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-ink">System Health</h2>
              {h && (
                <Badge variant={h.status === 'healthy' ? 'ok' : h.status === 'degraded' ? 'warn' : 'crit'}>
                  {h.status.toUpperCase()}
                </Badge>
              )}
            </div>
            {healthQ.isLoading || !h ? (
              <div className="space-y-2">
                <Skeleton className="h-9" />
                <Skeleton className="h-9" />
                <Skeleton className="h-9" />
              </div>
            ) : (
              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between rounded-control bg-elevated border border-line px-3 py-2">
                  <span className="text-ink-muted">PostgreSQL</span>
                  <Badge variant={h.database.status === 'healthy' ? 'ok' : 'crit'}>
                    {h.database.status}
                  </Badge>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated border border-line px-3 py-2">
                  <span className="text-ink-muted">Event Workers Active</span>
                  <span className="font-mono font-medium text-ink">{h.active_event_workers}</span>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated border border-line px-3 py-2">
                  <span className="text-ink-muted">Queue / Dead-Letter</span>
                  <span className="font-mono text-ink">
                    {h.queue_depth} / <span className={h.dead_letter_jobs > 0 ? 'text-crit' : 'text-ok'}>{h.dead_letter_jobs}</span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated border border-line px-3 py-2">
                  <span className="text-ink-muted">Notification Mode</span>
                  <Badge variant={h.notification_delivery_mode === 'simulate_failure' ? 'crit' : 'info'}>
                    {h.notification_delivery_mode}
                  </Badge>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated border border-line px-3 py-2">
                  <span className="text-ink-muted">SSE Dashboard Clients</span>
                  <span className="font-mono text-ink">{h.connected_sse_clients}</span>
                </div>
              </div>
            )}
          </div>
          <Link to="/health" className="ops-btn-secondary w-full text-xs">
            Open Diagnostics <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* Bottom row: Active incidents + Live event stream + Recent activity */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="ops-card p-4">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-ink">Active Incidents</h2>
            <Link to="/incidents" className="text-xs text-accent hover:underline">View all</Link>
          </div>
          {incidentsQ.isLoading ? (
            <Skeleton className="h-40" />
          ) : !incidentsQ.data?.items.length ? (
            <div className="py-10 text-center text-xs text-ink-faint">
              <ShieldAlert className="h-6 w-6 mx-auto mb-2 text-ok/70" />
              No active incidents right now.
            </div>
          ) : (
            <div className="space-y-2">
              {incidentsQ.data.items.map((inc) => (
                <Link
                  key={inc.id}
                  to={`/incidents/${inc.id}`}
                  className="block rounded-control border border-line bg-elevated p-2.5 hover:border-line-strong transition-colors"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-ink truncate">{inc.title}</span>
                    <SeverityBadge severity={inc.severity} />
                  </div>
                  <div className="flex items-center justify-between mt-1.5 text-[11px] text-ink-faint">
                    <span className="flex items-center gap-1.5">
                      <IncidentStatusBadge status={inc.status} />
                      <span>×{inc.occurrence_count}</span>
                    </span>
                    <span>{formatRelative(inc.last_occurred_at)}</span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="ops-card p-4">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-ink">Live Event Stream</h2>
            <Link to="/events" className="text-xs text-accent hover:underline">Explorer</Link>
          </div>
          {liveEvents.length === 0 ? (
            <div className="py-10 text-center text-xs text-ink-faint">
              Waiting for incoming events over SSE...
              <div className="mt-1 text-[11px]">Run the simulator or a Chaos Lab scenario to stream live events.</div>
            </div>
          ) : (
            <div className="space-y-1.5 max-h-72 overflow-y-auto">
              {liveEvents.slice(0, 10).map((ev) => (
                <button
                  key={ev.id}
                  onClick={() => setSelectedEventId(ev.id)}
                  className="w-full text-left rounded-control border border-line bg-elevated px-2.5 py-2 hover:border-line-strong transition-colors text-[11px]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-ink font-medium">{ev.device_id}</span>
                    <div className="flex items-center gap-1">
                      <Badge variant="accent">{ev.event_type}</Badge>
                      {ev.is_delayed && <Badge variant="warn">Delayed</Badge>}
                    </div>
                  </div>
                  <div className="flex items-center justify-between text-ink-faint mt-1">
                    <span className="font-mono truncate max-w-[65%]">{JSON.stringify(ev.payload)}</span>
                    <span>{formatShortTime(ev.received_at)}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="ops-card p-4">
          <h2 className="text-sm font-semibold text-ink mb-3">Recent Activity</h2>
          {activityQ.isLoading ? (
            <Skeleton className="h-40" />
          ) : !activityQ.data?.length ? (
            <div className="py-10 text-center text-xs text-ink-faint">No activity recorded yet.</div>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {activityQ.data.map((a) => (
                <div key={a.id} className="rounded-control border border-line bg-elevated px-2.5 py-2 text-[11px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-ink">{a.action}</span>
                    <span className="text-ink-faint">{formatRelative(a.created_at)}</span>
                  </div>
                  <div className="text-ink-muted mt-0.5 truncate">
                    {a.actor_name} · {a.resource_type} {a.resource_id ? `(${a.resource_id.slice(0, 12)})` : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <EventJourneyDrawer eventRowId={selectedEventId} onClose={() => setSelectedEventId(null)} />
    </div>
  )
}

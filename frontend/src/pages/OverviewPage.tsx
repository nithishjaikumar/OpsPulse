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
  const theme = useAppStore((s) => s.theme)
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null)

  const metricsQ = useQuery({
    queryKey: ['metrics'],
    queryFn: () => apiFetch<SystemMetrics>('/api/v1/system/metrics'),
    refetchInterval: streamStatus === 'connected' ? 15_000 : 10_000,
    staleTime: 5_000,
  })
  const m = metricsQ.data

  // Prioritize primary KPI metrics first; secondary panels load cleanly right after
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

  // Atelier signature palette for data visualization
  const receivedColor = theme === 'dark' ? '#C8AB78' : '#B39A68'
  const processedColor = theme === 'dark' ? '#65C9A5' : '#407660'

  const totalDevs = m?.devices.total || 0
  const onlinePct = totalDevs > 0 ? Math.round(((m?.devices.online || 0) / totalDevs) * 100) : 0
  const offlinePct = totalDevs > 0 ? Math.round(((m?.devices.offline || 0) / totalDevs) * 100) : 0
  const unknownPct = Math.max(0, 100 - onlinePct - offlinePct)

  return (
    <div className="space-y-5 max-w-[1600px] mx-auto">
      {/* Editorial Atelier Overview Header with Restrained Photography */}
      <section className="relative overflow-hidden rounded-2xl ops-card animate-atelier-up">
        <div
          className={`pointer-events-none absolute inset-0 ${
            theme === 'dark' ? 'atelier-photo-dark opacity-50' : 'atelier-photo-light opacity-85'
          }`}
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              theme === 'dark'
                ? 'linear-gradient(95deg, rgba(15,17,21,0.92) 0%, rgba(15,17,21,0.72) 55%, rgba(15,17,21,0.42) 100%)'
                : 'linear-gradient(95deg, rgba(245,243,239,0.96) 0%, rgba(245,243,239,0.84) 58%, rgba(245,243,239,0.48) 100%)',
          }}
          aria-hidden="true"
        />
        <div className="relative z-10 flex flex-col sm:flex-row sm:items-end justify-between gap-4 px-5 py-6 sm:px-7 sm:py-7">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-accent-ink">
              <span className="h-[1px] w-5 bg-accent" aria-hidden="true" />
              Fleet Command
            </div>
            <h2 className="text-2xl sm:text-3xl font-semibold tracking-[-0.03em] text-ink">
              Operations Overview
            </h2>
            <p className="text-xs sm:text-sm text-ink-muted">
              Real-time visibility. Reliable operations.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/devices" className="ops-btn-secondary text-xs py-2 px-3.5">
              Device Fleet
            </Link>
            <Link to="/incidents" className="ops-btn-primary text-xs py-2 px-3.5">
              Review Incidents <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </section>

      {/* Glossy KPI Grid */}
      <div className="grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-3.5">
        {metricsQ.isLoading || !m ? (
          Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-28" />)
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
              icon={<Cpu className="h-3.5 w-3.5" />}
            />
            <MetricCard
              label="Fleet Health"
              value={`${m.devices.fleet_health_pct}%`}
              sublabel={`${m.devices.online} reporting healthy`}
              tone={m.devices.fleet_health_pct >= 80 ? 'ok' : m.devices.fleet_health_pct >= 50 ? 'warn' : 'crit'}
              icon={<CheckCircle2 className="h-3.5 w-3.5" />}
              delayClass="atelier-delay-1"
            />
            <MetricCard
              label="Active Incidents"
              value={m.incidents.active}
              sublabel={`${m.incidents.critical_active} critical`}
              tone={m.incidents.critical_active > 0 ? 'crit' : m.incidents.active > 0 ? 'warn' : 'ok'}
              icon={<AlertTriangle className="h-3.5 w-3.5" />}
              delayClass="atelier-delay-2"
            />
            <MetricCard
              label="Events Received"
              value={m.events.total_received}
              sublabel={`${m.events.received_rate_per_min_5m}/min (5m avg)`}
              icon={<Activity className="h-3.5 w-3.5" />}
              delayClass="atelier-delay-3"
            />
            <MetricCard
              label="Events Processed"
              value={m.events.total_processed}
              sublabel={`Queue: ${m.queue.depth} · DLQ: ${m.queue.dead_letter}`}
              tone={m.queue.dead_letter > 0 ? 'crit' : m.queue.depth > 50 ? 'warn' : 'default'}
              icon={<Server className="h-3.5 w-3.5" />}
              delayClass="atelier-delay-4"
            />
            <div className="ops-card-interactive atelier-sheen p-4 sm:p-5 flex flex-col gap-2 animate-atelier-up atelier-delay-4">
              <div className="relative z-10 flex items-center justify-between gap-2 text-[11px] font-medium uppercase tracking-[0.05em] text-ink-faint">
                <span className="min-w-0 leading-tight">Incident Response</span>
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-control border border-line/80 bg-elevated/80 text-accent-ink">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
              </div>
              {m.incidents.mtta_seconds === null && m.incidents.mttr_seconds === null ? (
                <div className="relative z-10 space-y-1">
                  <div className="text-sm font-semibold leading-snug text-ink">
                    Awaiting incident data
                  </div>
                  <p className="text-[11px] leading-snug text-ink-muted">
                    Response metrics appear as incidents are acknowledged and resolved.
                  </p>
                </div>
              ) : (
                <div className="relative z-10 space-y-1.5">
                  <div
                    className="flex items-baseline justify-between gap-2 text-xs"
                    title="MTTA: Mean Time to Acknowledge"
                  >
                    <span className="text-ink-faint">MTTA</span>
                    <span className="text-base font-semibold tracking-tight tabular-nums text-ink">
                      {m.incidents.mtta_seconds !== null && m.incidents.mtta_seconds !== undefined
                        ? formatDuration(m.incidents.mtta_seconds)
                        : 'Awaiting data'}
                    </span>
                  </div>
                  <div
                    className="flex items-baseline justify-between gap-2 text-xs"
                    title="MTTR: Mean Time to Resolve"
                  >
                    <span className="text-ink-faint">MTTR</span>
                    <span className="text-base font-semibold tracking-tight tabular-nums text-ink">
                      {m.incidents.mttr_seconds !== null && m.incidents.mttr_seconds !== undefined
                        ? formatDuration(m.incidents.mttr_seconds)
                        : 'Awaiting data'}
                    </span>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* Main row: Champagne/Jade Throughput Chart + System Health & Fleet Distribution */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="ops-card atelier-sheen p-5 xl:col-span-2 flex flex-col">
          <div className="relative z-10 flex flex-wrap items-start justify-between gap-3 mb-4">
            <div>
              <h3 className="text-sm font-semibold tracking-tight text-ink">Event Throughput (Last 60m)</h3>
              <p className="text-[11px] text-ink-faint mt-0.5">
                Received vs. processed events per minute from PostgreSQL
              </p>
            </div>
            {m && (
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-muted">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: receivedColor }} />
                  Received
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: processedColor }} />
                  Processed
                </span>
                <span>
                  Ingest p95:{' '}
                  <strong className="text-ink font-mono">{m.process.ingest_latency_p95_ms}ms</strong>
                </span>
                <span>
                  Delayed:{' '}
                  <strong className="text-warn font-mono">{m.events.total_delayed}</strong>
                </span>
              </div>
            )}
          </div>
          <div className="relative z-10 h-64 w-full">
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center rounded-control border border-dashed border-line text-xs text-ink-faint">
                No event buckets in the last 60 minutes. Start the simulator to observe live throughput.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                  <defs>
                    <linearGradient id="atelierRecGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor={receivedColor} stopOpacity={0.30} />
                      <stop offset="95%" stopColor={receivedColor} stopOpacity={0.02} />
                    </linearGradient>
                    <linearGradient id="atelierProcGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor={processedColor} stopOpacity={0.28} />
                      <stop offset="95%" stopColor={processedColor} stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 4" stroke="var(--grid-stroke)" vertical={false} />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: 'rgb(var(--text-faint))', fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                    minTickGap={26}
                  />
                  <YAxis
                    tick={{ fill: 'rgb(var(--text-faint))', fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                    allowDecimals={false}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: 'rgb(var(--bg-surface))',
                      border: '1px solid rgb(var(--border-strong))',
                      borderRadius: 10,
                      fontSize: 12,
                      color: 'rgb(var(--text-primary))',
                      boxShadow: 'var(--shadow-card)',
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="received"
                    name="Received"
                    stroke={receivedColor}
                    strokeDasharray="4 3"
                    fill="url(#atelierRecGrad)"
                    strokeWidth={2}
                    animationDuration={450}
                  />
                  <Area
                    type="monotone"
                    dataKey="processed"
                    name="Processed"
                    stroke={processedColor}
                    fill="url(#atelierProcGrad)"
                    strokeWidth={2.2}
                    animationDuration={500}
                  />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        {/* System Health + Device Status Distribution */}
        <div className="ops-card atelier-sheen p-5 flex flex-col justify-between gap-4">
          <div className="relative z-10 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold tracking-tight text-ink">System Health</h3>
              {h && (
                <Badge variant={h.status === 'healthy' ? 'ok' : h.status === 'degraded' ? 'warn' : 'crit'}>
                  {h.status.toUpperCase()}
                </Badge>
              )}
            </div>

            {/* Device Status Distribution Bar */}
            {m && totalDevs > 0 && (
              <div className="space-y-2 rounded-control border border-line/80 bg-elevated/60 p-3">
                <div className="flex items-center justify-between text-[11px] font-medium text-ink-muted">
                  <span>Device Distribution</span>
                  <span className="font-mono text-ink">{m.devices.online}/{totalDevs} online</span>
                </div>
                <div className="flex h-2 w-full overflow-hidden rounded-pill bg-subtle">
                  {onlinePct > 0 && (
                    <div
                      className="h-full bg-ok transition-all duration-500"
                      style={{ width: `${onlinePct}%` }}
                      title={`Online: ${m.devices.online}`}
                    />
                  )}
                  {offlinePct > 0 && (
                    <div
                      className="h-full bg-crit transition-all duration-500"
                      style={{ width: `${offlinePct}%` }}
                      title={`Offline: ${m.devices.offline}`}
                    />
                  )}
                  {unknownPct > 0 && (
                    <div
                      className="h-full bg-ink-faint/50 transition-all duration-500"
                      style={{ width: `${unknownPct}%` }}
                      title={`Unknown: ${m.devices.unknown}`}
                    />
                  )}
                </div>
                <div className="flex items-center justify-between text-[10px] text-ink-faint">
                  <span>Online {onlinePct}%</span>
                  <span>Offline {offlinePct}%</span>
                  {m.devices.unknown > 0 && <span>Unknown {unknownPct}%</span>}
                </div>
              </div>
            )}

            {healthQ.isLoading || !h ? (
              <div className="space-y-2">
                <Skeleton className="h-9" />
                <Skeleton className="h-9" />
                <Skeleton className="h-9" />
              </div>
            ) : (
              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between rounded-control bg-elevated/70 border border-line/80 px-3 py-2">
                  <span className="text-ink-muted">PostgreSQL</span>
                  <Badge variant={h.database.status === 'healthy' ? 'ok' : 'crit'}>
                    {h.database.status}
                  </Badge>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated/70 border border-line/80 px-3 py-2">
                  <span className="text-ink-muted">Event Workers Active</span>
                  <span className="font-mono font-medium text-ink">{h.active_event_workers}</span>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated/70 border border-line/80 px-3 py-2">
                  <span className="text-ink-muted">Queue / Dead-Letter</span>
                  <span className="font-mono text-ink">
                    {h.queue_depth} /{' '}
                    <span className={h.dead_letter_jobs > 0 ? 'text-crit' : 'text-ok'}>
                      {h.dead_letter_jobs}
                    </span>
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated/70 border border-line/80 px-3 py-2">
                  <span className="text-ink-muted">Notification Mode</span>
                  <Badge variant={h.notification_delivery_mode === 'simulate_failure' ? 'crit' : 'info'}>
                    {h.notification_delivery_mode}
                  </Badge>
                </div>
                <div className="flex items-center justify-between rounded-control bg-elevated/70 border border-line/80 px-3 py-2">
                  <span className="text-ink-muted">SSE Dashboard Clients</span>
                  <span className="font-mono text-ink">{h.connected_sse_clients}</span>
                </div>
              </div>
            )}
          </div>
          <Link to="/health" className="relative z-10 ops-btn-secondary w-full text-xs">
            Open Diagnostics <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* Bottom row: Active Incidents + Live Event Stream + Recent Activity */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="ops-card atelier-sheen p-5">
          <div className="relative z-10 flex items-center justify-between mb-3.5">
            <h3 className="text-sm font-semibold tracking-tight text-ink">Active Incidents</h3>
            <Link to="/incidents" className="text-xs font-medium text-accent-ink hover:underline">
              View all
            </Link>
          </div>
          <div className="relative z-10">
            {incidentsQ.isLoading ? (
              <Skeleton className="h-40" />
            ) : !incidentsQ.data?.items.length ? (
              <div className="py-10 text-center text-xs text-ink-faint">
                <ShieldAlert className="h-6 w-6 mx-auto mb-2 text-ok/75" />
                No active incidents right now.
              </div>
            ) : (
              <div className="space-y-2">
                {incidentsQ.data.items.map((inc) => (
                  <Link
                    key={inc.id}
                    to={`/incidents/${inc.id}`}
                    className="block rounded-control border border-line/80 bg-elevated/65 p-3 hover:border-accent/40 hover:bg-surface/80 transition-all"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-ink truncate">{inc.title}</span>
                      <SeverityBadge severity={inc.severity} pulse={inc.status === 'open'} />
                    </div>
                    <div className="flex items-center justify-between mt-2 text-[11px] text-ink-faint">
                      <span className="flex items-center gap-1.5">
                        <IncidentStatusBadge status={inc.status} />
                        <span className="font-mono">×{inc.occurrence_count}</span>
                      </span>
                      <span>{formatRelative(inc.last_occurred_at)}</span>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="ops-card atelier-sheen p-5">
          <div className="relative z-10 flex items-center justify-between mb-3.5">
            <h3 className="text-sm font-semibold tracking-tight text-ink">Live Event Stream</h3>
            <Link to="/events" className="text-xs font-medium text-accent-ink hover:underline">
              Explorer
            </Link>
          </div>
          <div className="relative z-10">
            {liveEvents.length === 0 ? (
              <div className="py-10 text-center text-xs text-ink-faint">
                Waiting for incoming events over SSE...
                <div className="mt-1 text-[11px]">Run the simulator or a Chaos Lab scenario to stream live telemetry.</div>
              </div>
            ) : (
              <div className="space-y-1.5 max-h-72 overflow-y-auto pr-1">
                {liveEvents.slice(0, 10).map((ev) => (
                  <button
                    key={ev.id}
                    onClick={() => setSelectedEventId(ev.id)}
                    className="w-full text-left rounded-control border border-line/80 bg-elevated/65 px-3 py-2 hover:border-accent/40 hover:bg-surface/80 transition-all text-[11px] animate-atelier-fade"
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
                      <span className="tabular-nums">{formatShortTime(ev.received_at)}</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="ops-card atelier-sheen p-5">
          <h3 className="relative z-10 text-sm font-semibold tracking-tight text-ink mb-3.5">
            Recent Activity
          </h3>
          <div className="relative z-10">
            {activityQ.isLoading ? (
              <Skeleton className="h-40" />
            ) : !activityQ.data?.length ? (
              <div className="py-10 text-center text-xs text-ink-faint">No activity recorded yet.</div>
            ) : (
              <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                {activityQ.data.map((a) => (
                  <div
                    key={a.id}
                    className="rounded-control border border-line/80 bg-elevated/65 px-3 py-2 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-ink font-medium">{a.action}</span>
                      <span className="text-ink-faint tabular-nums">{formatRelative(a.created_at)}</span>
                    </div>
                    <div className="text-ink-muted mt-0.5 truncate">
                      {a.actor_name} · {a.resource_type}{' '}
                      {a.resource_id ? `(${a.resource_id.slice(0, 12)})` : ''}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      <EventJourneyDrawer eventRowId={selectedEventId} onClose={() => setSelectedEventId(null)} />
    </div>
  )
}

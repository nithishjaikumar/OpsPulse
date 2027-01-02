import { useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, CartesianGrid } from 'recharts'
import { ArrowLeft, KeyRound, Copy, Check, Lock } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { Device, DeviceConnectionHistory, Incident, OpsEvent } from '@/types/api'
import { formatLocalTime, formatShortTime } from '@/utils/format'
import {
  Badge,
  ConnectionBadge,
  ErrorState,
  IncidentStatusBadge,
  Modal,
  SeverityBadge,
  Skeleton,
} from '@/components/ui'

export default function DeviceDetailPage() {
  const { deviceId } = useParams<{ deviceId: string }>()
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const [rotatedKey, setRotatedKey] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const deviceQ = useQuery({
    queryKey: ['device', deviceId],
    queryFn: () => apiFetch<Device>(`/api/v1/devices/${encodeURIComponent(deviceId!)}`),
    enabled: Boolean(deviceId),
  })
  const telemetryQ = useQuery({
    queryKey: ['device-telemetry', deviceId],
    queryFn: () =>
      apiFetch<{
        temperature_series: Array<{ ts: string; temperature_c: number; is_delayed: boolean }>
        battery_series: Array<{ ts: string; battery_pct: number; is_delayed: boolean }>
        recent_events: OpsEvent[]
        incidents: Incident[]
      }>(`/api/v1/devices/${encodeURIComponent(deviceId!)}/telemetry`),
    enabled: Boolean(deviceId),
  })
  const historyQ = useQuery({
    queryKey: ['device-history', deviceId],
    queryFn: () =>
      apiFetch<DeviceConnectionHistory[]>(`/api/v1/devices/${encodeURIComponent(deviceId!)}/history`),
    enabled: Boolean(deviceId),
  })

  const rotateMut = useMutation({
    mutationFn: () => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<{ device: Device; api_key: string }>(
        `/api/v1/devices/${encodeURIComponent(deviceId!)}/rotate-key`,
        { method: 'POST' },
      )
    },
    onSuccess: (res) => {
      setRotatedKey(res.api_key)
      qc.invalidateQueries({ queryKey: ['device', deviceId] })
      addToast({ type: 'success', title: 'Device API key rotated' })
    },
  })

  if (deviceQ.isError) return <ErrorState message={(deviceQ.error as Error).message} onRetry={() => deviceQ.refetch()} />
  if (deviceQ.isLoading || !deviceQ.data) return <Skeleton className="h-96" />

  const d = deviceQ.data
  const tempSeries = (telemetryQ.data?.temperature_series || []).map((p) => ({
    ...p,
    label: formatShortTime(p.ts),
  }))

  return (
    <div className="space-y-4 max-w-[1500px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/devices" className="ops-btn-secondary py-1.5 px-2.5 text-xs">
            <ArrowLeft className="h-3.5 w-3.5" /> Fleet
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-ink">{d.name}</h2>
              <ConnectionBadge status={d.connection_status} />
            </div>
            <p className="text-xs font-mono text-ink-faint">
              {d.device_id} · {d.location} · {d.device_type}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {!writable && (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" /> Read-only
            </Badge>
          )}
          <button
            onClick={() => writable && rotateMut.mutate()}
            disabled={!writable || rotateMut.isPending}
            title={writable ? undefined : WRITE_ROLE_TOOLTIP}
            className="ops-btn-secondary text-xs"
          >
            <KeyRound className="h-3.5 w-3.5" /> Rotate API Key
          </button>
        </div>
      </div>

      {/* Metadata strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div className="ops-card p-3">
          <div className="text-ink-faint">Last Contact</div>
          <div className="font-mono text-ink mt-1">{formatLocalTime(d.last_contact_at)}</div>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">Last Unique Event Time</div>
          <div className="font-mono text-ink mt-1">{formatLocalTime(d.last_event_occurred_at)}</div>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">Latest Sequence</div>
          <div className="font-mono text-ink mt-1">{d.last_event_seq ?? '—'}</div>
        </div>
        <div className="ops-card p-3">
          <div className="text-ink-faint">API Key Prefix</div>
          <div className="font-mono text-ink mt-1">{d.api_key_prefix}…</div>
        </div>
      </div>

      {/* Telemetry chart */}
      <div className="ops-card p-4">
        <h3 className="text-sm font-semibold text-ink mb-3">Historical Temperature Telemetry (°C)</h3>
        <div className="h-60">
          {tempSeries.length === 0 ? (
            <div className="flex h-full items-center justify-center text-xs text-ink-faint">
              No temperature readings recorded yet for this device.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={tempSeries} margin={{ top: 5, right: 16, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 4" stroke="var(--grid-stroke)" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: 'rgb(var(--text-faint))', fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={24} />
                <YAxis tick={{ fill: 'rgb(var(--text-faint))', fontSize: 10 }} axisLine={false} tickLine={false} />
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
                <Line type="monotone" dataKey="temperature_c" name="Temp (°C)" stroke="rgb(var(--accent))" strokeWidth={2.2} dot={{ r: 2.5, fill: 'rgb(var(--accent))' }} connectNulls />
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Related Incidents</h3>
          {!telemetryQ.data?.incidents.length ? (
            <p className="text-xs text-ink-faint py-4">No incidents for this device.</p>
          ) : (
            <div className="space-y-2">
              {telemetryQ.data.incidents.map((inc) => (
                <Link
                  key={inc.id}
                  to={`/incidents/${inc.id}`}
                  className="flex items-center justify-between rounded-control border border-line bg-elevated px-3 py-2 text-xs hover:border-line-strong"
                >
                  <div className="min-w-0">
                    <div className="font-medium text-ink truncate">{inc.title}</div>
                    <div className="text-[11px] text-ink-faint">{formatLocalTime(inc.last_occurred_at)} · ×{inc.occurrence_count}</div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <SeverityBadge severity={inc.severity} />
                    <IncidentStatusBadge status={inc.status} />
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="ops-card p-4 space-y-2.5">
          <h3 className="text-sm font-semibold text-ink">Connection History</h3>
          {!historyQ.data?.length ? (
            <p className="text-xs text-ink-faint py-4">No status transitions recorded.</p>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {historyQ.data.map((h) => (
                <div key={h.id} className="rounded-control border border-line bg-elevated px-3 py-2 text-xs">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5">
                      <Badge variant="neutral">{h.previous_status}</Badge>
                      <span className="text-ink-faint">→</span>
                      <ConnectionBadge status={h.new_status} />
                    </div>
                    <span className="text-[10px] font-mono text-ink-faint">{formatLocalTime(h.changed_at)}</span>
                  </div>
                  <p className="text-[11px] text-ink-muted mt-1">{h.reason}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <Modal open={Boolean(rotatedKey)} onClose={() => setRotatedKey(null)} title="New Device API Key">
        <div className="space-y-3 text-xs">
          <p className="text-ink-muted">Copy the rotated key now. The previous key has been invalidated.</p>
          <div className="flex items-center gap-2 rounded-control border border-line bg-canvas p-2.5">
            <code className="flex-1 break-all font-mono text-[11px] text-ok">{rotatedKey}</code>
            <button
              onClick={() => {
                if (rotatedKey) navigator.clipboard.writeText(rotatedKey)
                setCopied(true)
                setTimeout(() => setCopied(false), 2000)
              }}
              className="ops-btn-secondary py-1 px-2"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  )
}

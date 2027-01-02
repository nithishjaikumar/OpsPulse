import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, Search, Cpu, Copy, Check, Lock } from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useDebounce } from '@/hooks/useDebounce'
import { useAppStore } from '@/stores/appStore'
import { canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { Device, Paginated } from '@/types/api'
import { formatRelative, formatTelemetrySummary } from '@/utils/format'
import {
  Badge,
  ConnectionBadge,
  EmptyState,
  ErrorState,
  Modal,
  SeverityBadge,
  Skeleton,
} from '@/components/ui'

export default function DevicesPage() {
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebounce(search, 250)
  const [location, setLocation] = useState('')
  const [deviceType, setDeviceType] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)

  const [regOpen, setRegOpen] = useState(false)
  const [newKey, setNewKey] = useState<{ deviceId: string; apiKey: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const [form, setForm] = useState({
    device_id: '',
    name: '',
    device_type: 'thermal_sensor',
    location: 'Bengaluru DC1',
  })

  const facetsQ = useQuery({
    queryKey: ['device-facets'],
    queryFn: () => apiFetch<{ locations: string[]; device_types: string[] }>('/api/v1/devices/facets'),
    staleTime: 60_000,
  })

  const devicesQ = useQuery({
    queryKey: ['devices', debouncedSearch, location, deviceType, status, page],
    queryFn: () => {
      const p = new URLSearchParams({ page: String(page), page_size: '20' })
      if (debouncedSearch) p.set('search', debouncedSearch)
      if (location) p.set('location', location)
      if (deviceType) p.set('device_type', deviceType)
      if (status) p.set('connection_status', status)
      return apiFetch<Paginated<Device>>(`/api/v1/devices?${p.toString()}`)
    },
    staleTime: 5_000,
  })

  const regMutation = useMutation({
    mutationFn: () => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<{ device: Device; api_key: string }>('/api/v1/devices', {
        method: 'POST',
        body: JSON.stringify(form),
      })
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ['devices'] })
      qc.invalidateQueries({ queryKey: ['device-facets'] })
      qc.invalidateQueries({ queryKey: ['metrics'] })
      setRegOpen(false)
      setNewKey({ deviceId: res.device.device_id, apiKey: res.api_key })
      setForm({ device_id: '', name: '', device_type: 'thermal_sensor', location: 'Bengaluru DC1' })
      addToast({ type: 'success', title: 'Device Registered', description: res.device.device_id })
    },
    onError: (err) => {
      addToast({
        type: 'error',
        title: 'Registration failed',
        description: err instanceof ApiError ? err.message : 'Unable to register device',
      })
    },
  })

  const handleRegister = (e: FormEvent) => {
    e.preventDefault()
    regMutation.mutate()
  }

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Device Fleet</h2>
          <p className="text-xs text-ink-muted">
            Connectivity status is tracked independently from active incident severity.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {!writable && (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" /> Read-only
            </Badge>
          )}
          <button
            onClick={() => writable && setRegOpen(true)}
            disabled={!writable}
            title={writable ? undefined : WRITE_ROLE_TOOLTIP}
            className="ops-btn-primary text-xs"
          >
            <Plus className="h-4 w-4" /> Register Device
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="ops-card p-3 flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="h-3.5 w-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-ink-faint" />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            placeholder="Search by device ID, name, or location..."
            className="ops-input pl-8 py-1.5 text-xs"
          />
        </div>
        <select
          value={location}
          onChange={(e) => {
            setLocation(e.target.value)
            setPage(1)
          }}
          className="ops-input w-auto py-1.5 text-xs"
          aria-label="Filter by location"
        >
          <option value="">All locations</option>
          {facetsQ.data?.locations.map((loc) => (
            <option key={loc} value={loc}>{loc}</option>
          ))}
        </select>
        <select
          value={deviceType}
          onChange={(e) => {
            setDeviceType(e.target.value)
            setPage(1)
          }}
          className="ops-input w-auto py-1.5 text-xs"
          aria-label="Filter by device type"
        >
          <option value="">All types</option>
          {facetsQ.data?.device_types.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            setPage(1)
          }}
          className="ops-input w-auto py-1.5 text-xs"
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          <option value="online">Online</option>
          <option value="offline">Offline</option>
          <option value="unknown">Unknown</option>
        </select>
      </div>

      {devicesQ.isError && (
        <ErrorState message={(devicesQ.error as Error).message} onRetry={() => devicesQ.refetch()} />
      )}

      <div className="ops-card overflow-hidden">
        {devicesQ.isLoading ? (
          <div className="p-4 space-y-2">
            {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-10" />)}
          </div>
        ) : !devicesQ.data?.items.length ? (
          <EmptyState
            icon={<Cpu className="h-8 w-8" />}
            title="No devices found"
            description="Adjust your filters or register a new device to start ingesting telemetry."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-line bg-elevated text-[11px] uppercase tracking-wider text-ink-faint">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Device</th>
                  <th className="px-4 py-2.5 font-medium">Location</th>
                  <th className="px-4 py-2.5 font-medium">Type</th>
                  <th className="px-4 py-2.5 font-medium">Connectivity</th>
                  <th className="px-4 py-2.5 font-medium">Incidents</th>
                  <th className="px-4 py-2.5 font-medium">Latest Telemetry</th>
                  <th className="px-4 py-2.5 font-medium">Last Seen</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {devicesQ.data.items.map((d) => (
                  <tr key={d.id} className="hover:bg-elevated/60 transition-colors">
                    <td className="px-4 py-3">
                      <Link
                        to={`/devices/${encodeURIComponent(d.device_id)}`}
                        className="font-medium text-ink hover:text-accent"
                      >
                        {d.name}
                      </Link>
                      <div className="font-mono text-[11px] text-ink-faint">{d.device_id}</div>
                    </td>
                    <td className="px-4 py-3 text-ink-muted">{d.location}</td>
                    <td className="px-4 py-3">
                      <Badge variant="neutral">{d.device_type}</Badge>
                    </td>
                    <td className="px-4 py-3">
                      <ConnectionBadge status={d.connection_status} />
                    </td>
                    <td className="px-4 py-3">
                      {d.active_incident_count > 0 ? (
                        <div className="flex items-center gap-1.5">
                          <SeverityBadge severity={d.highest_active_severity || 'warning'} />
                          <span className="font-mono text-ink-muted">{d.active_incident_count}</span>
                        </div>
                      ) : (
                        <span className="text-ink-faint">None</span>
                      )}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-ink-secondary">
                      {formatTelemetrySummary(d.latest_telemetry)}
                    </td>
                    <td className="px-4 py-3 text-ink-muted whitespace-nowrap">
                      {formatRelative(d.last_contact_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {devicesQ.data && devicesQ.data.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-xs text-ink-muted">
            <span>
              Page {devicesQ.data.page} of {devicesQ.data.total_pages} ({devicesQ.data.total} devices)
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
                disabled={page >= devicesQ.data.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="ops-btn-secondary py-1 px-2.5 text-xs"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Register modal */}
      <Modal open={regOpen} onClose={() => setRegOpen(false)} title="Register New Device">
        <form onSubmit={handleRegister} className="space-y-3.5 text-xs">
          <div>
            <label className="block text-ink-muted mb-1">Device ID (unique slug)</label>
            <input
              required
              pattern="^[a-zA-Z0-9][a-zA-Z0-9._-]*$"
              value={form.device_id}
              onChange={(e) => setForm({ ...form, device_id: e.target.value })}
              placeholder="dev-pune-01"
              className="ops-input font-mono text-xs"
            />
          </div>
          <div>
            <label className="block text-ink-muted mb-1">Display Name</label>
            <input
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Warehouse Rack Thermal Sensor"
              className="ops-input text-xs"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-ink-muted mb-1">Device Type</label>
              <select
                value={form.device_type}
                onChange={(e) => setForm({ ...form, device_type: e.target.value })}
                className="ops-input text-xs"
              >
                <option value="thermal_sensor">thermal_sensor</option>
                <option value="power_unit">power_unit</option>
                <option value="edge_gateway">edge_gateway</option>
                <option value="hvac_controller">hvac_controller</option>
              </select>
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Location</label>
              <input
                required
                value={form.location}
                onChange={(e) => setForm({ ...form, location: e.target.value })}
                className="ops-input text-xs"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setRegOpen(false)} className="ops-btn-secondary text-xs">
              Cancel
            </button>
            <button type="submit" disabled={regMutation.isPending} className="ops-btn-primary text-xs">
              {regMutation.isPending ? 'Registering...' : 'Register Device'}
            </button>
          </div>
        </form>
      </Modal>

      {/* One-time API key modal */}
      <Modal open={Boolean(newKey)} onClose={() => setNewKey(null)} title="Device API Key Generated">
        <div className="space-y-3 text-xs">
          <p className="text-ink-muted">
            Store this <code className="text-ink">X-Device-Key</code> securely for{' '}
            <strong className="text-ink font-mono">{newKey?.deviceId}</strong>. For security, it will only be shown once.
          </p>
          <div className="flex items-center gap-2 rounded-control border border-line bg-canvas p-2.5">
            <code className="flex-1 break-all font-mono text-[11px] text-ok">{newKey?.apiKey}</code>
            <button
              onClick={() => {
                if (newKey) navigator.clipboard.writeText(newKey.apiKey)
                setCopied(true)
                setTimeout(() => setCopied(false), 2000)
              }}
              className="ops-btn-secondary py-1 px-2 text-xs shrink-0"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}
            </button>
          </div>
          <div className="flex justify-end">
            <button onClick={() => setNewKey(null)} className="ops-btn-primary text-xs">Done</button>
          </div>
        </div>
      </Modal>
    </div>
  )
}

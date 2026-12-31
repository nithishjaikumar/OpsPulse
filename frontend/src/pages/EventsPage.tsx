import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Pause, Play, Download, Search, Activity } from 'lucide-react'
import { apiFetch, getApiBase } from '@/api/client'
import { useDebounce } from '@/hooks/useDebounce'
import { useAppStore } from '@/stores/appStore'
import type { OpsEvent, Paginated } from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import { Badge, EmptyState, ErrorState, Skeleton } from '@/components/ui'
import { EventJourneyDrawer } from '@/features/EventJourneyDrawer'

export default function EventsPage() {
  const livePaused = useAppStore((s) => s.livePaused)
  const setLivePaused = useAppStore((s) => s.setLivePaused)
  const missedWhilePaused = useAppStore((s) => s.missedWhilePaused)
  const liveEvents = useAppStore((s) => s.liveEvents)
  const accessToken = useAppStore((s) => s.accessToken)

  const [tab, setTab] = useState<'historical' | 'live'>('historical')
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebounce(search, 250)
  const [deviceFilter, setDeviceFilter] = useState('')
  const [eventType, setEventType] = useState('')
  const [delayedOnly, setDelayedOnly] = useState(false)
  const [page, setPage] = useState(1)
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const devicesListQ = useQuery({
    queryKey: ['devices-filter-list'],
    queryFn: () => apiFetch<Paginated<{ device_id: string }>>('/api/v1/devices?page=1&page_size=100'),
    staleTime: 60_000,
  })

  const eventsQ = useQuery({
    queryKey: ['events', debouncedSearch, deviceFilter, eventType, delayedOnly, page],
    queryFn: () => {
      const p = new URLSearchParams({ page: String(page), page_size: '30' })
      if (debouncedSearch) p.set('search', debouncedSearch)
      if (deviceFilter) p.set('device_id', deviceFilter)
      if (eventType) p.set('event_type', eventType)
      if (delayedOnly) p.set('is_delayed', 'true')
      return apiFetch<Paginated<OpsEvent>>(`/api/v1/events?${p.toString()}`)
    },
    staleTime: 4_000,
  })

  const handleExport = async () => {
    const p = new URLSearchParams({ limit: '1000' })
    if (eventType) p.set('event_type', eventType)
    const res = await fetch(`${getApiBase()}/api/v1/events/export?${p.toString()}`, {
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
      credentials: 'include',
    })
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'opspulse-events.csv'
    a.click()
    URL.revokeObjectURL(url)
  }

  const rows = tab === 'live' ? liveEvents : eventsQ.data?.items || []

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Event Explorer</h2>
          <p className="text-xs text-ink-muted">
            Click any event row to open its full Event Journey & explainable rule evaluation trace.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              setLivePaused(!livePaused)
              if (livePaused) eventsQ.refetch()
            }}
            className="ops-btn-secondary text-xs"
          >
            {livePaused ? <Play className="h-3.5 w-3.5 text-ok" /> : <Pause className="h-3.5 w-3.5 text-warn" />}
            {livePaused ? `Resume Live (${missedWhilePaused} missed)` : 'Pause Live Display'}
          </button>
          <button onClick={handleExport} className="ops-btn-secondary text-xs">
            <Download className="h-3.5 w-3.5" /> Export CSV
          </button>
        </div>
      </div>

      {/* Mode tabs + filters */}
      <div className="ops-card p-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1 rounded-control bg-elevated p-0.5 border border-line">
          <button
            onClick={() => setTab('historical')}
            className={`px-3 py-1.5 text-xs font-medium rounded-control transition-colors ${
              tab === 'historical' ? 'bg-accent text-white' : 'text-ink-muted hover:text-ink'
            }`}
          >
            Historical DB ({eventsQ.data?.total ?? '—'})
          </button>
          <button
            onClick={() => setTab('live')}
            className={`px-3 py-1.5 text-xs font-medium rounded-control transition-colors ${
              tab === 'live' ? 'bg-accent text-white' : 'text-ink-muted hover:text-ink'
            }`}
          >
            Live Buffer ({liveEvents.length})
          </button>
        </div>

        {tab === 'historical' && (
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-faint" />
              <input
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value)
                  setPage(1)
                }}
                placeholder="Search event/device ID..."
                className="ops-input pl-8 py-1.5 text-xs w-52"
              />
            </div>
            <select
              value={deviceFilter}
              onChange={(e) => {
                setDeviceFilter(e.target.value)
                setPage(1)
              }}
              className="ops-input w-auto py-1.5 text-xs"
              aria-label="Filter by device"
            >
              <option value="">All devices</option>
              {(devicesListQ.data?.items || []).map((d) => (
                <option key={d.device_id} value={d.device_id}>{d.device_id}</option>
              ))}
            </select>
            <select
              value={eventType}
              onChange={(e) => {
                setEventType(e.target.value)
                setPage(1)
              }}
              className="ops-input w-auto py-1.5 text-xs"
              aria-label="Filter by event type"
            >
              <option value="">All event types</option>
              <option value="temperature">temperature</option>
              <option value="heartbeat">heartbeat</option>
              <option value="battery">battery</option>
              <option value="hardware_error">hardware_error</option>
            </select>
            <label className="flex items-center gap-1.5 text-xs text-ink-muted cursor-pointer">
              <input
                type="checkbox"
                checked={delayedOnly}
                onChange={(e) => {
                  setDelayedOnly(e.target.checked)
                  setPage(1)
                }}
                className="rounded border-line"
              />
              Delayed only
            </label>
          </div>
        )}
      </div>

      {tab === 'historical' && eventsQ.isError && (
        <ErrorState message={(eventsQ.error as Error).message} onRetry={() => eventsQ.refetch()} />
      )}

      <div className="ops-card overflow-hidden">
        {tab === 'historical' && eventsQ.isLoading ? (
          <div className="p-4 space-y-2">
            {Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-9" />)}
          </div>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<Activity className="h-8 w-8" />}
            title={tab === 'live' ? 'Waiting for live SSE events' : 'No matching events'}
            description={
              tab === 'live'
                ? 'Start the device simulator or run a Chaos Lab scenario to watch events stream in real time.'
                : 'Try adjusting your search or filter criteria.'
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-line bg-elevated text-[11px] uppercase tracking-wider text-ink-faint">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Event ID</th>
                  <th className="px-4 py-2.5 font-medium">Device</th>
                  <th className="px-4 py-2.5 font-medium">Type</th>
                  <th className="px-4 py-2.5 font-medium">Payload</th>
                  <th className="px-4 py-2.5 font-medium">Status</th>
                  <th className="px-4 py-2.5 font-medium">Occurred</th>
                  <th className="px-4 py-2.5 font-medium">Received</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((ev) => (
                  <tr
                    key={ev.id}
                    onClick={() => setSelectedId(ev.id)}
                    className="hover:bg-elevated/70 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-2.5 font-mono text-[11px] text-ink max-w-[180px] truncate">
                      {ev.event_id}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-ink-secondary whitespace-nowrap">
                      {ev.device_id}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <div className="flex items-center gap-1">
                        <Badge variant="accent">{ev.event_type}</Badge>
                        {ev.is_delayed && <Badge variant="warn">Delayed</Badge>}
                        {ev.is_buffered_replay && <Badge variant="info">Replay</Badge>}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-ink-muted max-w-xs truncate">
                      {JSON.stringify(ev.payload)}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <Badge
                        variant={
                          ev.processing_status === 'processed'
                            ? 'ok'
                            : ev.processing_status === 'dead_letter'
                              ? 'crit'
                              : 'warn'
                        }
                      >
                        {ev.processing_status}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-ink-muted whitespace-nowrap">
                      {formatLocalTime(ev.occurred_at)}
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-ink-faint whitespace-nowrap">
                      {formatLocalTime(ev.received_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'historical' && eventsQ.data && eventsQ.data.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-xs text-ink-muted">
            <span>
              Page {eventsQ.data.page} of {eventsQ.data.total_pages} ({eventsQ.data.total.toLocaleString()} events)
            </span>
            <div className="flex gap-1.5">
              <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="ops-btn-secondary py-1 px-2.5 text-xs">
                Previous
              </button>
              <button disabled={page >= eventsQ.data.total_pages} onClick={() => setPage((p) => p + 1)} className="ops-btn-secondary py-1 px-2.5 text-xs">
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      <EventJourneyDrawer eventRowId={selectedId} onClose={() => setSelectedId(null)} />
    </div>
  )
}

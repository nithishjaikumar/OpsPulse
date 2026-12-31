import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search, Cpu, AlertTriangle, GitBranch, ArrowRight } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { useDebounce } from '@/hooks/useDebounce'
import { Badge, SeverityBadge } from '@/components/ui'

interface SearchResult {
  devices: Array<{ device_id: string; name: string; location: string; status: string }>
  incidents: Array<{ id: string; title: string; severity: string; status: string; device_id: string }>
  rules: Array<{ id: string; name: string; category: string; severity: string; is_enabled: boolean }>
}

const QUICK_NAV = [
  { label: 'Operations Overview', path: '/' },
  { label: 'Device Fleet', path: '/devices' },
  { label: 'Live Event Explorer', path: '/events' },
  { label: 'Incident Center', path: '/incidents' },
  { label: 'Rules Engine', path: '/rules' },
  { label: 'Chaos Engineering Lab', path: '/chaos' },
  { label: 'System Health', path: '/health' },
  { label: 'Notification Center', path: '/notifications' },
  { label: 'Settings', path: '/settings' },
]

export function CommandPalette() {
  const open = useAppStore((s) => s.commandOpen)
  const setOpen = useAppStore((s) => s.setCommandOpen)
  const [query, setQuery] = useState('')
  const debounced = useDebounce(query, 180)
  const [results, setResults] = useState<SearchResult | null>(null)
  const [loading, setLoading] = useState(false)
  const navigate = useNavigate()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen(!useAppStore.getState().commandOpen)
      } else if (e.key === 'Escape' && useAppStore.getState().commandOpen) {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setOpen])

  useEffect(() => {
    if (!open || !debounced.trim()) {
      setResults(null)
      return
    }
    let cancelled = false
    setLoading(true)
    apiFetch<SearchResult>(`/api/v1/system/search?q=${encodeURIComponent(debounced.trim())}`)
      .then((res) => {
        if (!cancelled) setResults(res)
      })
      .catch(() => {
        if (!cancelled) setResults(null)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, debounced])

  if (!open) return null

  const go = (path: string) => {
    setOpen(false)
    setQuery('')
    navigate(path)
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 pt-[12vh] px-4 backdrop-blur-[1px]"
      onClick={() => setOpen(false)}
    >
      <div
        className="ops-card w-full max-w-xl shadow-2xl overflow-hidden border-line-strong"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          <Search className="h-4 w-4 text-ink-faint" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search devices, incidents, rules, or jump to page..."
            className="w-full bg-transparent text-sm text-ink placeholder:text-ink-faint focus:outline-none"
          />
          <kbd className="rounded border border-line bg-elevated px-1.5 py-0.5 text-[10px] text-ink-faint">
            ESC
          </kbd>
        </div>
        <div className="max-h-96 overflow-y-auto p-2 text-xs">
          {!debounced.trim() && (
            <div className="space-y-1">
              <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                Quick Navigation
              </div>
              {QUICK_NAV.map((item) => (
                <button
                  key={item.path}
                  onClick={() => go(item.path)}
                  className="flex w-full items-center justify-between rounded-control px-2.5 py-2 text-left text-ink hover:bg-subtle"
                >
                  <span>{item.label}</span>
                  <ArrowRight className="h-3.5 w-3.5 text-ink-faint" />
                </button>
              ))}
            </div>
          )}

          {loading && <div className="px-3 py-6 text-center text-ink-faint">Searching...</div>}

          {results && !loading && (
            <div className="space-y-3">
              {results.devices.length > 0 && (
                <div>
                  <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                    Devices
                  </div>
                  {results.devices.map((d) => (
                    <button
                      key={d.device_id}
                      onClick={() => go(`/devices/${encodeURIComponent(d.device_id)}`)}
                      className="flex w-full items-center justify-between rounded-control px-2.5 py-2 text-left hover:bg-subtle"
                    >
                      <span className="flex items-center gap-2 text-ink">
                        <Cpu className="h-3.5 w-3.5 text-ink-faint" />
                        <span className="font-mono text-[11px]">{d.device_id}</span>
                        <span className="text-ink-muted">{d.name}</span>
                      </span>
                      <Badge variant={d.status === 'online' ? 'ok' : d.status === 'offline' ? 'crit' : 'neutral'}>
                        {d.status}
                      </Badge>
                    </button>
                  ))}
                </div>
              )}

              {results.incidents.length > 0 && (
                <div>
                  <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                    Incidents
                  </div>
                  {results.incidents.map((i) => (
                    <button
                      key={i.id}
                      onClick={() => go(`/incidents/${i.id}`)}
                      className="flex w-full items-center justify-between rounded-control px-2.5 py-2 text-left hover:bg-subtle"
                    >
                      <span className="flex items-center gap-2 text-ink truncate">
                        <AlertTriangle className="h-3.5 w-3.5 text-warn shrink-0" />
                        <span className="truncate">{i.title}</span>
                      </span>
                      <SeverityBadge severity={i.severity} />
                    </button>
                  ))}
                </div>
              )}

              {results.rules.length > 0 && (
                <div>
                  <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                    Rules
                  </div>
                  {results.rules.map((r) => (
                    <button
                      key={r.id}
                      onClick={() => go('/rules')}
                      className="flex w-full items-center justify-between rounded-control px-2.5 py-2 text-left hover:bg-subtle"
                    >
                      <span className="flex items-center gap-2 text-ink">
                        <GitBranch className="h-3.5 w-3.5 text-accent" />
                        <span>{r.name}</span>
                      </span>
                      <Badge variant={r.is_enabled ? 'ok' : 'neutral'}>{r.category}</Badge>
                    </button>
                  ))}
                </div>
              )}

              {results.devices.length === 0 &&
                results.incidents.length === 0 &&
                results.rules.length === 0 && (
                  <div className="px-3 py-6 text-center text-ink-faint">
                    No matching devices, incidents, or rules.
                  </div>
                )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

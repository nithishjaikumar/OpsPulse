import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { getApiBase } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { OpsEvent } from '@/types/api'

/**
 * Authenticated Server-Sent Events hook with:
 * - Exponential reconnect backoff
 * - Batched UI event flushing (prevents high-frequency render overload)
 * - Authoritative query invalidation on reconnect so missed updates are reconciled
 */
export function useSSE(enabled: boolean) {
  const qc = useQueryClient()
  const accessToken = useAppStore((s) => s.accessToken)
  const setStreamStatus = useAppStore((s) => s.setStreamStatus)
  const setLastSyncAt = useAppStore((s) => s.setLastSyncAt)
  const pushLiveEvents = useAppStore((s) => s.pushLiveEvents)
  const addToast = useAppStore((s) => s.addToast)

  const pendingEventsRef = useRef<OpsEvent[]>([])
  const hadConnectedRef = useRef(false)

  useEffect(() => {
    if (!enabled || !accessToken) {
      setStreamStatus('offline')
      return
    }

    let es: EventSource | null = null
    let closed = false
    let retryMs = 1000
    let reconnectTimer: number | null = null
    const topicsToInvalidate = new Set<string>()

    // Batch flush incoming events & query invalidations every 300ms
    const flushTimer = window.setInterval(() => {
      if (pendingEventsRef.current.length > 0) {
        const batch = pendingEventsRef.current.splice(0, pendingEventsRef.current.length)
        pushLiveEvents(batch)
      }
      if (topicsToInvalidate.size > 0) {
        const keys = Array.from(topicsToInvalidate)
        topicsToInvalidate.clear()
        for (const k of keys) {
          qc.invalidateQueries({ queryKey: [k] })
        }
      }
    }, 300)

    const scheduleInvalidate = (...keys: string[]) => {
      for (const k of keys) topicsToInvalidate.add(k)
    }

    const connect = () => {
      if (closed) return
      setStreamStatus(hadConnectedRef.current ? 'reconnecting' : 'connecting')
      // Same-origin proxy delivers first-party HttpOnly opspulse_access cookie automatically;
      // avoids placing bearer JWTs in URL query strings.
      const url = `${getApiBase()}/api/v1/stream`
      es = new EventSource(url, { withCredentials: true })

      es.onopen = () => {
        retryMs = 1000
        setStreamStatus('connected')
        setLastSyncAt(new Date().toISOString())
        // Reconcile authoritative state after any reconnect
        if (hadConnectedRef.current) {
          scheduleInvalidate('metrics', 'health', 'devices', 'incidents', 'events', 'notifications', 'unread')
        }
        hadConnectedRef.current = true
      }

      es.onmessage = (msgEvent) => {
        try {
          const env = JSON.parse(msgEvent.data) as { topic: string; ts: string; data: any }
          setLastSyncAt(env.ts || new Date().toISOString())

          if (env.topic === 'event.accepted') {
            pendingEventsRef.current.push(env.data as OpsEvent)
            scheduleInvalidate('metrics')
          } else if (env.topic === 'event.processed') {
            scheduleInvalidate('events', 'metrics')
          } else if (env.topic === 'device.status_changed') {
            scheduleInvalidate('devices', 'metrics', 'health')
          } else if (env.topic === 'incident.created') {
            scheduleInvalidate('incidents', 'metrics', 'devices')
            addToast({
              type: env.data.severity === 'critical' ? 'error' : 'warning',
              title: 'New Incident Created',
              description: env.data.title,
            })
          } else if (env.topic === 'incident.updated' || env.topic === 'incident.resolved') {
            // Patch the matching incident row in place when SSE carries status fields (avoids redundant full-list refetch)
            const incData = env.data as {
              id?: string
              status?: string
              acknowledged_at?: string
              acknowledged_by_name?: string
              resolved_at?: string
              resolved_by_name?: string
              occurrence_count?: number
              last_occurred_at?: string
            }
            if (incData?.id) {
              qc.setQueriesData<{ items?: Array<Record<string, unknown>> }>(
                { queryKey: ['incidents'] },
                (old: { items?: Array<Record<string, unknown>> } | undefined) => {
                  if (!old?.items) return old
                  let changed = false
                  const items = old.items.map((row: Record<string, unknown>) => {
                    if (row.id !== incData.id) return row
                    changed = true
                    return {
                      ...row,
                      ...(incData.status ? { status: incData.status } : {}),
                      ...(incData.acknowledged_at ? { acknowledged_at: incData.acknowledged_at } : {}),
                      ...(incData.acknowledged_by_name
                        ? { acknowledged_by_name: incData.acknowledged_by_name }
                        : {}),
                      ...(incData.resolved_at ? { resolved_at: incData.resolved_at } : {}),
                      ...(incData.resolved_by_name ? { resolved_by_name: incData.resolved_by_name } : {}),
                      ...(incData.occurrence_count !== undefined
                        ? { occurrence_count: incData.occurrence_count }
                        : {}),
                      ...(incData.last_occurred_at ? { last_occurred_at: incData.last_occurred_at } : {}),
                    }
                  })
                  return changed ? { ...old, items } : old
                },
              )
            }
            scheduleInvalidate('metrics')
          } else if (env.topic === 'notification.created') {
            scheduleInvalidate('notifications', 'unread')
          }
        } catch {
          // ignore malformed keepalives
        }
      }

      es.onerror = () => {
        es?.close()
        es = null
        if (closed) return
        setStreamStatus('reconnecting')
        reconnectTimer = window.setTimeout(connect, retryMs)
        retryMs = Math.min(retryMs * 2, 15000)
      }
    }

    connect()

    return () => {
      closed = true
      if (reconnectTimer) window.clearTimeout(reconnectTimer)
      window.clearInterval(flushTimer)
      es?.close()
    }
  }, [enabled, accessToken, qc, setStreamStatus, setLastSyncAt, pushLiveEvents, addToast])
}

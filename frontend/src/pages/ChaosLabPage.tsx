import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, Loader2, CheckCircle2, XCircle, ShieldAlert, Lock } from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { canRunChaos, CHAOS_VIEWER_MESSAGE } from '@/utils/permissions'
import type { ChaosScenario, ChaosScenarioResult } from '@/types/api'
import { Badge, EmptyState, ErrorState, Skeleton } from '@/components/ui'

export default function ChaosLabPage() {
  const qc = useQueryClient()
  const operator = useAppStore((s) => s.operator)
  const chaosAllowed = canRunChaos(operator)
  const isDemo = operator?.role === 'demo'
  const isAdminDemoMode = operator?.role === 'admin_demo'
  const [runningId, setRunningId] = useState<string | null>(null)
  const [results, setResults] = useState<Record<string, ChaosScenarioResult>>({})

  const scenariosQ = useQuery({
    queryKey: ['chaos-scenarios', operator?.role],
    queryFn: () => apiFetch<ChaosScenario[]>('/api/v1/simulation/scenarios'),
    enabled: chaosAllowed,
  })

  const runScenario = async (id: string) => {
    if (!chaosAllowed) return
    setRunningId(id)
    try {
      const res = await apiFetch<ChaosScenarioResult>(`/api/v1/simulation/run/${id}`, {
        method: 'POST',
      })
      setResults((prev) => ({ ...prev, [id]: res }))
      qc.invalidateQueries({ queryKey: ['metrics'] })
      qc.invalidateQueries({ queryKey: ['events'] })
      qc.invalidateQueries({ queryKey: ['incidents'] })
      qc.invalidateQueries({ queryKey: ['devices'] })
    } catch (err) {
      setResults((prev) => ({
        ...prev,
        [id]: {
          scenario_id: id,
          scenario_name: id,
          status: 'failed',
          started_at: new Date().toISOString(),
          finished_at: new Date().toISOString(),
          duration_ms: 0,
          expected_behaviour: 'Scenario executes cleanly.',
          observed_behaviour: err instanceof ApiError ? err.message : 'Execution failed',
          metrics: {},
          event_ids: [],
          incident_ids: [],
          logs: [],
        },
      }))
    } finally {
      setRunningId(null)
    }
  }

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Chaos Engineering Lab</h2>
          <p className="text-xs text-ink-muted">
            Executes real backend, database, queue, and notification failure scenarios and verifies actual DB outcomes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {isDemo && (
            <Badge variant="neutral">Safe non-destructive subset</Badge>
          )}
          {isAdminDemoMode && (
            <Badge variant="accent">Workspace-scoped scenarios</Badge>
          )}
          <Badge variant="warn">
            <ShieldAlert className="h-3 w-3" /> DEMO_MODE Guarded
          </Badge>
        </div>
      </div>

      {!chaosAllowed ? (
        <div className="ops-card">
          <EmptyState
            icon={<Lock className="h-8 w-8 text-ink-faint" />}
            title="Simulation scenarios are restricted"
            description={CHAOS_VIEWER_MESSAGE}
          />
        </div>
      ) : (
        <>
          {scenariosQ.isError && (
            <ErrorState message={(scenariosQ.error as Error).message} onRetry={() => scenariosQ.refetch()} />
          )}

          {scenariosQ.isLoading ? (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-44" />)}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
              {(scenariosQ.data || []).map((s) => {
                const r = results[s.id]
                const busy = runningId === s.id
                return (
                  <div key={s.id} className="ops-card p-4 flex flex-col justify-between gap-3">
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <Badge variant="accent">{s.category}</Badge>
                        {r && (
                          <Badge variant={r.status === 'passed' ? 'ok' : 'crit'}>
                            {r.status === 'passed' ? (
                              <CheckCircle2 className="h-3 w-3" />
                            ) : (
                              <XCircle className="h-3 w-3" />
                            )}
                            {r.status.toUpperCase()} ({r.duration_ms}ms)
                          </Badge>
                        )}
                      </div>
                      <h3 className="text-sm font-semibold text-ink">{s.name}</h3>
                      <p className="text-xs text-ink-muted">{s.description}</p>
                      <p className="text-[11px] text-ink-faint">
                        <strong>Expected:</strong> {s.expected_behaviour}
                      </p>
                    </div>

                    {r && (
                      <div className="rounded-control border border-line bg-elevated p-2.5 text-[11px] space-y-1">
                        <div className={r.status === 'passed' ? 'text-ok font-medium' : 'text-crit font-medium'}>
                          Observed: {r.observed_behaviour}
                        </div>
                        {r.logs.length > 0 && (
                          <pre className="font-mono text-[10px] text-ink-muted whitespace-pre-wrap max-h-24 overflow-y-auto">
                            {r.logs.join('\n')}
                          </pre>
                        )}
                      </div>
                    )}

                    <button
                      disabled={Boolean(runningId)}
                      onClick={() => runScenario(s.id)}
                      className="ops-btn-secondary w-full text-xs"
                    >
                      {busy ? (
                        <>
                          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Running...
                        </>
                      ) : (
                        <>
                          <Play className="h-3.5 w-3.5" /> Run Scenario
                        </>
                      )}
                    </button>
                  </div>
                )
              })}
            </div>
          )}
        </>
      )}
    </div>
  )
}

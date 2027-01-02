import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Play, Power, GitBranch, Pencil, History, Lock } from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import { canWrite, WRITE_ROLE_TOOLTIP } from '@/utils/permissions'
import type { Rule, RuleDryRunResult, RuleEvaluation } from '@/types/api'
import { formatLocalTime } from '@/utils/format'
import { Badge, EmptyState, ErrorState, Modal, SeverityBadge, Skeleton } from '@/components/ui'

type RuleFormState = {
  name: string
  description: string
  category: 'threshold' | 'inactivity' | 'event_type'
  event_type: string
  field_path: string
  operator: 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'ne'
  threshold_value: string
  inactivity_seconds: string
  severity: 'info' | 'warning' | 'critical'
  device_scope: string
  location_scope: string
  notify_on_trigger: boolean
}

const EMPTY_FORM: RuleFormState = {
  name: '',
  description: '',
  category: 'threshold',
  event_type: 'temperature',
  field_path: 'temperature_c',
  operator: 'gt',
  threshold_value: '80',
  inactivity_seconds: '60',
  severity: 'critical',
  device_scope: '',
  location_scope: '',
  notify_on_trigger: true,
}

export default function RulesPage() {
  const qc = useQueryClient()
  const addToast = useAppStore((s) => s.addToast)
  const operator = useAppStore((s) => s.operator)
  const writable = canWrite(operator)
  const [modalOpen, setModalOpen] = useState(false)
  const [editingRule, setEditingRule] = useState<Rule | null>(null)
  const [historyRule, setHistoryRule] = useState<Rule | null>(null)
  const [form, setForm] = useState<RuleFormState>(EMPTY_FORM)

  const [sandboxRuleId, setSandboxRuleId] = useState<string>('')
  const [sandboxEventType, setSandboxEventType] = useState('temperature')
  const [sandboxPayload, setSandboxPayload] = useState('{"temperature_c": 88.5}')
  const [sandboxSeconds, setSandboxSeconds] = useState('90')
  const [sandboxDelayed, setSandboxDelayed] = useState(false)
  const [dryResult, setDryResult] = useState<RuleDryRunResult | null>(null)

  const rulesQ = useQuery({
    queryKey: ['rules'],
    queryFn: () => apiFetch<Rule[]>('/api/v1/rules'),
  })

  const historyQ = useQuery({
    queryKey: ['rule-evaluations', historyRule?.id],
    queryFn: () => apiFetch<RuleEvaluation[]>(`/api/v1/rules/${historyRule!.id}/evaluations?limit=40`),
    enabled: Boolean(historyRule),
  })

  const toggleMut = useMutation({
    mutationFn: (id: string) => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      return apiFetch<Rule>(`/api/v1/rules/${id}/toggle`, { method: 'POST' })
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['rules'] })
      addToast({ type: 'info', title: `${r.name} ${r.is_enabled ? 'enabled' : 'disabled'}` })
    },
  })

  const saveMut = useMutation({
    mutationFn: () => {
      if (!writable) throw new Error(WRITE_ROLE_TOOLTIP)
      const body: Record<string, any> = {
        name: form.name,
        description: form.description,
        severity: form.severity,
        device_scope: form.device_scope || null,
        location_scope: form.location_scope || null,
        notify_on_trigger: form.notify_on_trigger,
      }
      if (!editingRule) {
        body.category = form.category
        body.is_enabled = true
      }
      const cat = editingRule ? editingRule.category : form.category
      if (cat === 'threshold') {
        body.event_type = form.event_type
        body.field_path = form.field_path
        body.operator = form.operator
        body.threshold_value = Number(form.threshold_value)
      } else if (cat === 'inactivity') {
        body.inactivity_seconds = Number(form.inactivity_seconds)
      } else {
        body.event_type = form.event_type
      }
      if (editingRule) {
        return apiFetch<Rule>(`/api/v1/rules/${editingRule.id}`, {
          method: 'PATCH',
          body: JSON.stringify(body),
        })
      }
      return apiFetch<Rule>('/api/v1/rules', { method: 'POST', body: JSON.stringify(body) })
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['rules'] })
      setModalOpen(false)
      setEditingRule(null)
      setForm(EMPTY_FORM)
      addToast({
        type: 'success',
        title: editingRule ? `Rule Updated (v${r.version})` : 'Rule Created',
        description: r.name,
      })
    },
    onError: (err) => {
      addToast({
        type: 'error',
        title: editingRule ? 'Rule update failed' : 'Rule creation failed',
        description: err instanceof ApiError ? err.message : 'Invalid rule configuration',
      })
    },
  })

  const dryRunMut = useMutation({
    mutationFn: () => {
      let parsed: Record<string, any> = {}
      try {
        parsed = JSON.parse(sandboxPayload)
      } catch {
        throw new Error('Sample payload must be valid JSON.')
      }
      return apiFetch<RuleDryRunResult>('/api/v1/rules/dry-run', {
        method: 'POST',
        body: JSON.stringify({
          rule_id: sandboxRuleId,
          event_type: sandboxEventType,
          payload: parsed,
          seconds_since_last_contact: Number(sandboxSeconds),
          is_delayed: sandboxDelayed,
        }),
      })
    },
    onSuccess: (res) => setDryResult(res),
    onError: (err) => addToast({ type: 'error', title: 'Dry-run error', description: (err as Error).message }),
  })

  const openCreate = () => {
    setEditingRule(null)
    setForm(EMPTY_FORM)
    setModalOpen(true)
  }

  const openEdit = (r: Rule) => {
    setEditingRule(r)
    setForm({
      name: r.name,
      description: r.description || '',
      category: r.category,
      event_type: r.event_type || 'temperature',
      field_path: r.field_path || 'temperature_c',
      operator: r.operator || 'gt',
      threshold_value: r.threshold_value !== null ? String(r.threshold_value) : '80',
      inactivity_seconds: r.inactivity_seconds !== null ? String(r.inactivity_seconds) : '60',
      severity: r.severity,
      device_scope: r.device_scope || '',
      location_scope: r.location_scope || '',
      notify_on_trigger: r.notify_on_trigger,
    })
    setModalOpen(true)
  }

  const submitSave = (e: FormEvent) => {
    e.preventDefault()
    saveMut.mutate()
  }

  const rules = rulesQ.data || []

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink">Dynamic Rules Engine</h2>
          <p className="text-xs text-ink-muted">
            Safe declarative rules (threshold, inactivity, event-type) with versioning and explainable evaluation traces.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {!writable && (
            <Badge variant="neutral">
              <Lock className="h-3 w-3" aria-hidden="true" /> Read-only
            </Badge>
          )}
          <button
            onClick={() => writable && openCreate()}
            disabled={!writable}
            title={writable ? undefined : WRITE_ROLE_TOOLTIP}
            className="ops-btn-primary text-xs"
          >
            <Plus className="h-4 w-4" /> New Rule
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
            Rule creation, editing, and toggling require <strong className="font-medium text-ink">Operator</strong> or{' '}
            <strong className="font-medium text-ink">Administrator</strong> role. The Dry-Run Sandbox and Evaluation Traces remain available.
          </span>
        </div>
      )}

      {rulesQ.isError && <ErrorState message={(rulesQ.error as Error).message} onRetry={() => rulesQ.refetch()} />}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="ops-card overflow-hidden xl:col-span-2">
          {rulesQ.isLoading ? (
            <div className="p-4 space-y-2">
              {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-14" />)}
            </div>
          ) : !rules.length ? (
            <EmptyState
              icon={<GitBranch className="h-8 w-8" />}
              title="No rules configured"
              description="Create your first threshold, inactivity, or event-type rule."
            />
          ) : (
            <div className="divide-y divide-line">
              {rules.map((r) => {
                const cond =
                  r.category === 'threshold'
                    ? `${r.event_type}.${r.field_path} ${r.operator} ${r.threshold_value}`
                    : r.category === 'inactivity'
                      ? `no contact >= ${r.inactivity_seconds}s`
                      : `event_type == '${r.event_type}'`
                return (
                  <div key={r.id} className="p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 hover:bg-elevated/40">
                    <div className="space-y-1 flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-ink">{r.name}</span>
                        <Badge variant="neutral">v{r.version}</Badge>
                        <Badge variant="accent">{r.category}</Badge>
                        <SeverityBadge severity={r.severity} />
                        {r.device_scope && <Badge variant="info">scope: {r.device_scope}</Badge>}
                        {!r.is_enabled && <Badge variant="neutral">Disabled</Badge>}
                      </div>
                      <p className="font-mono text-[11px] text-ink-secondary">{cond}</p>
                      {r.description && <p className="text-[11px] text-ink-faint">{r.description}</p>}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                      <button
                        onClick={() => {
                          setSandboxRuleId(r.id)
                          if (r.event_type) setSandboxEventType(r.event_type)
                          setDryResult(null)
                        }}
                        className="ops-btn-secondary py-1.5 px-2.5 text-xs"
                        aria-label={`Test rule ${r.name}`}
                      >
                        <Play className="h-3.5 w-3.5" /> Test
                      </button>
                      <button
                        onClick={() => setHistoryRule(r)}
                        className="ops-btn-secondary py-1.5 px-2.5 text-xs"
                        aria-label={`View evaluations for ${r.name}`}
                      >
                        <History className="h-3.5 w-3.5" /> Trace
                      </button>
                      <button
                        onClick={() => writable && openEdit(r)}
                        disabled={!writable}
                        title={writable ? undefined : WRITE_ROLE_TOOLTIP}
                        className="ops-btn-secondary py-1.5 px-2.5 text-xs"
                        aria-label={`Edit rule ${r.name}`}
                      >
                        <Pencil className="h-3.5 w-3.5" /> Edit
                      </button>
                      <button
                        onClick={() => writable && toggleMut.mutate(r.id)}
                        disabled={!writable || toggleMut.isPending}
                        title={writable ? undefined : WRITE_ROLE_TOOLTIP}
                        className={`ops-btn py-1.5 px-2.5 text-xs border ${
                          r.is_enabled
                            ? 'border-ok/30 bg-ok/10 text-ok hover:bg-ok/20'
                            : 'border-line bg-elevated text-ink-muted hover:bg-subtle'
                        }`}
                        aria-label={`Toggle rule ${r.name}`}
                      >
                        <Power className="h-3.5 w-3.5" />
                        {r.is_enabled ? 'On' : 'Off'}
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        {/* Dry-Run Sandbox */}
        <div className="ops-card p-4 space-y-3 h-fit">
          <div>
            <h3 className="text-sm font-semibold text-ink">Dry-Run Rule Sandbox</h3>
            <p className="text-[11px] text-ink-faint">
              Reuses the exact backend rules evaluator with zero DB mutation or alerts.
            </p>
          </div>
          <div className="space-y-2.5 text-xs">
            <div>
              <label className="block text-ink-muted mb-1">Rule</label>
              <select
                value={sandboxRuleId}
                onChange={(e) => setSandboxRuleId(e.target.value)}
                className="ops-input text-xs"
                aria-label="Select rule for dry-run"
              >
                <option value="">Select a rule...</option>
                {rules.map((r) => (
                  <option key={r.id} value={r.id}>{r.name} ({r.category})</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Event Type</label>
              <input
                value={sandboxEventType}
                onChange={(e) => setSandboxEventType(e.target.value)}
                className="ops-input font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Sample JSON Payload</label>
              <textarea
                rows={3}
                value={sandboxPayload}
                onChange={(e) => setSandboxPayload(e.target.value)}
                className="ops-input font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Seconds Since Last Contact (inactivity rules)</label>
              <input
                type="number"
                value={sandboxSeconds}
                onChange={(e) => setSandboxSeconds(e.target.value)}
                className="ops-input font-mono text-xs"
              />
            </div>
            <label className="flex items-center gap-1.5 text-ink-muted cursor-pointer">
              <input type="checkbox" checked={sandboxDelayed} onChange={(e) => setSandboxDelayed(e.target.checked)} />
              Simulate delayed/buffered event
            </label>
            <button
              disabled={!sandboxRuleId || dryRunMut.isPending}
              onClick={() => dryRunMut.mutate()}
              className="ops-btn-primary w-full text-xs"
            >
              <Play className="h-3.5 w-3.5" /> {dryRunMut.isPending ? 'Evaluating...' : 'Run Dry-Run Evaluation'}
            </button>
          </div>

          {dryResult && (
            <div className="rounded-control border border-line bg-elevated p-3 text-xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-ink">Evaluation Output</span>
                <Badge variant={dryResult.matched ? 'crit' : 'ok'}>
                  {dryResult.matched ? 'MATCHED' : 'NO MATCH'}
                </Badge>
              </div>
              <p className="font-mono text-[11px] text-ink-secondary">
                Condition: {dryResult.expected_condition}
              </p>
              <p className="font-mono text-[11px] text-ink-secondary">
                Actual: {JSON.stringify(dryResult.actual_value)}
              </p>
              <p className="text-[11px] text-ink-muted">{dryResult.reason}</p>
              <p className="text-[11px] text-accent">Action: {dryResult.expected_action}</p>
            </div>
          )}
        </div>
      </div>

      {/* Create / Edit Modal */}
      <Modal
        open={modalOpen}
        onClose={() => {
          setModalOpen(false)
          setEditingRule(null)
        }}
        title={editingRule ? `Edit Rule — ${editingRule.name} (v${editingRule.version})` : 'Create Detection Rule'}
      >
        <form onSubmit={submitSave} className="space-y-3 text-xs">
          <div>
            <label className="block text-ink-muted mb-1">Rule Name</label>
            <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="ops-input text-xs" placeholder="Rack Overheat Warning" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-ink-muted mb-1">Category</label>
              <select
                value={form.category}
                disabled={Boolean(editingRule)}
                onChange={(e) => setForm({ ...form, category: e.target.value as any })}
                className="ops-input text-xs disabled:opacity-60"
              >
                <option value="threshold">threshold</option>
                <option value="inactivity">inactivity</option>
                <option value="event_type">event_type</option>
              </select>
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Severity</label>
              <select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value as any })} className="ops-input text-xs">
                <option value="info">info</option>
                <option value="warning">warning</option>
                <option value="critical">critical</option>
              </select>
            </div>
          </div>

          {form.category !== 'inactivity' && (
            <div>
              <label className="block text-ink-muted mb-1">Event Type</label>
              <input required value={form.event_type} onChange={(e) => setForm({ ...form, event_type: e.target.value })} className="ops-input font-mono text-xs" />
            </div>
          )}

          {form.category === 'threshold' && (
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block text-ink-muted mb-1">Field Path</label>
                <input required value={form.field_path} onChange={(e) => setForm({ ...form, field_path: e.target.value })} className="ops-input font-mono text-xs" />
              </div>
              <div>
                <label className="block text-ink-muted mb-1">Operator</label>
                <select value={form.operator} onChange={(e) => setForm({ ...form, operator: e.target.value as any })} className="ops-input font-mono text-xs">
                  <option value="gt">&gt; (gt)</option>
                  <option value="gte">&gt;= (gte)</option>
                  <option value="lt">&lt; (lt)</option>
                  <option value="lte">&lt;= (lte)</option>
                  <option value="eq">== (eq)</option>
                  <option value="ne">!= (ne)</option>
                </select>
              </div>
              <div>
                <label className="block text-ink-muted mb-1">Threshold</label>
                <input required type="number" step="any" value={form.threshold_value} onChange={(e) => setForm({ ...form, threshold_value: e.target.value })} className="ops-input font-mono text-xs" />
              </div>
            </div>
          )}

          {form.category === 'inactivity' && (
            <div>
              <label className="block text-ink-muted mb-1">Inactivity Duration (seconds, min 5)</label>
              <input required type="number" min={5} value={form.inactivity_seconds} onChange={(e) => setForm({ ...form, inactivity_seconds: e.target.value })} className="ops-input font-mono text-xs" />
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-ink-muted mb-1">Device Scope (optional)</label>
              <input value={form.device_scope} onChange={(e) => setForm({ ...form, device_scope: e.target.value })} placeholder="All devices" className="ops-input font-mono text-xs" />
            </div>
            <div>
              <label className="block text-ink-muted mb-1">Location Scope (optional)</label>
              <input value={form.location_scope} onChange={(e) => setForm({ ...form, location_scope: e.target.value })} placeholder="All locations" className="ops-input text-xs" />
            </div>
          </div>

          <div>
            <label className="block text-ink-muted mb-1">Description</label>
            <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} className="ops-input text-xs" />
          </div>

          <label className="flex items-center gap-2 text-ink-muted cursor-pointer">
            <input type="checkbox" checked={form.notify_on_trigger} onChange={(e) => setForm({ ...form, notify_on_trigger: e.target.checked })} />
            Queue notification outbox alert when triggered
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className="ops-btn-secondary text-xs">Cancel</button>
            <button type="submit" disabled={saveMut.isPending} className="ops-btn-primary text-xs">
              {saveMut.isPending ? 'Saving...' : editingRule ? 'Save Changes' : 'Create Rule'}
            </button>
          </div>
        </form>
      </Modal>

      {/* Evaluation Trace Modal */}
      <Modal
        open={Boolean(historyRule)}
        onClose={() => setHistoryRule(null)}
        title={`Rule Evaluation Trace — ${historyRule?.name || ''}`}
        maxWidth="max-w-2xl"
      >
        {historyQ.isLoading ? (
          <Skeleton className="h-40" />
        ) : !historyQ.data?.length ? (
          <p className="text-xs text-ink-faint py-6 text-center">No evaluations persisted for this rule yet.</p>
        ) : (
          <div className="space-y-2 text-xs">
            {historyQ.data.map((ev) => (
              <div key={ev.id} className="rounded-control border border-line bg-elevated p-3 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-ink">
                    {ev.device_id} · v{ev.rule_version}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {ev.is_historical && <Badge variant="info">Historical</Badge>}
                    <Badge variant={ev.matched ? 'crit' : 'neutral'}>
                      {ev.matched ? ev.action_taken : 'no_match'}
                    </Badge>
                  </div>
                </div>
                <p className="font-mono text-[11px] text-ink-secondary">
                  {ev.expected_condition} | actual={JSON.stringify(ev.actual_value)}
                </p>
                <p className="text-[11px] text-ink-muted">{ev.reason}</p>
                <p className="text-[10px] font-mono text-ink-faint">{formatLocalTime(ev.evaluated_at)}</p>
              </div>
            ))}
          </div>
        )}
      </Modal>
    </div>
  )
}

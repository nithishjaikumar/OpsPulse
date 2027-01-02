import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Save, Sun, Moon, RotateCcw, ShieldCheck } from 'lucide-react'
import { apiFetch, ApiError } from '@/api/client'
import { useAppStore, type ThemePreference } from '@/stores/appStore'
import { canEditProfile, isAdminDemo, roleBadgeText } from '@/utils/permissions'
import type { Operator } from '@/types/api'
import { Badge, Modal } from '@/components/ui'

const THEME_OPTIONS: Array<{
  id: ThemePreference
  title: string
  subtitle: string
  icon: typeof Sun
}> = [
  {
    id: 'light',
    title: 'Porcelain (Light)',
    subtitle: 'Warm stone, misty mountain light, pearl glass, champagne accents.',
    icon: Sun,
  },
  {
    id: 'dark',
    title: 'Obsidian (Dark)',
    subtitle: 'Obsidian charcoal, architectural glass, titanium type, warm gold.',
    icon: Moon,
  },
]

export default function SettingsPage() {
  const operator = useAppStore((s) => s.operator)
  const accessToken = useAppStore((s) => s.accessToken)
  const setAuth = useAppStore((s) => s.setAuth)
  const themePreference = useAppStore((s) => s.themePreference)
  const setThemePreference = useAppStore((s) => s.setThemePreference)
  const addToast = useAppStore((s) => s.addToast)
  const qc = useQueryClient()

  const [resetOpen, setResetOpen] = useState(false)
  const [fullName, setFullName] = useState(operator?.full_name || '')
  const [inApp, setInApp] = useState(operator?.notification_preferences.in_app ?? true)
  const [smtp, setSmtp] = useState(operator?.notification_preferences.smtp ?? false)
  const [minSeverity, setMinSeverity] = useState<'info' | 'warning' | 'critical'>(
    operator?.notification_preferences.min_severity || 'info',
  )

  const profileEditable = canEditProfile(operator)
  const isEvalWorkspace = isAdminDemo(operator)

  const resetMut = useMutation({
    mutationFn: () =>
      apiFetch<{ message: string }>('/api/v1/auth/admin-demo/reset', {
        method: 'POST',
      }),
    onSuccess: async (res) => {
      setResetOpen(false)
      await qc.invalidateQueries()
      addToast({
        type: 'success',
        title: 'Demo workspace reset',
        description: res.message,
      })
    },
    onError: (err) => {
      addToast({
        type: 'error',
        title: 'Reset failed',
        description: err instanceof ApiError ? err.message : 'Unable to reset workspace right now.',
      })
    },
  })

  const saveMut = useMutation({
    mutationFn: () =>
      apiFetch<Operator>('/api/v1/auth/me/preferences', {
        method: 'PATCH',
        body: JSON.stringify({ full_name: fullName, in_app: inApp, smtp, min_severity: minSeverity }),
      }),
    onSuccess: (updated) => {
      if (accessToken) setAuth(accessToken, updated)
      addToast({ type: 'success', title: 'Preferences saved' })
    },
    onError: (err) => {
      addToast({
        type: 'error',
        title: 'Unable to save preferences',
        description: err instanceof ApiError ? err.message : 'Request failed.',
      })
    },
  })

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    saveMut.mutate()
  }

  return (
    <div className="space-y-5 max-w-3xl mx-auto animate-atelier-up">
      <div>
        <h2 className="text-lg font-semibold tracking-tight text-ink">Settings</h2>
        <p className="text-xs text-ink-muted mt-0.5">
          Appearance edition, account details, and persisted alert notification preferences.
        </p>
      </div>

      {/* 3-Way Theme Selector */}
      <section className="ops-card atelier-sheen p-5 space-y-4">
        <div className="relative z-10">
          <h3 className="text-sm font-semibold text-ink">Appearance</h3>
          <p className="text-xs text-ink-muted mt-0.5">
            Choose between Porcelain Edition (Light) and Obsidian Edition (Dark).
          </p>
        </div>
        <div className="relative z-10 grid grid-cols-1 sm:grid-cols-2 gap-3">
          {THEME_OPTIONS.map(({ id, title, subtitle, icon: Icon }) => {
            const active = themePreference === id
            return (
              <button
                key={id}
                type="button"
                onClick={() => setThemePreference(id)}
                aria-pressed={active}
                className={`text-left rounded-card border p-3.5 transition-all duration-200 ${
                  active
                    ? 'border-accent/60 bg-accent-soft shadow-sm'
                    : 'border-line bg-elevated/60 hover:border-line-strong hover:bg-surface/80'
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span
                    className={`flex h-8 w-8 items-center justify-center rounded-control border ${
                      active
                        ? 'border-accent/40 bg-surface text-accent-ink'
                        : 'border-line bg-surface/70 text-ink-muted'
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                  </span>
                  {active && <Badge variant="accent">Active</Badge>}
                </div>
                <div className="text-xs font-semibold text-ink">{title}</div>
                <div className="text-[11px] text-ink-muted mt-1 leading-relaxed">{subtitle}</div>
              </button>
            )
          })}
        </div>
      </section>

      {/* Account & Alert Preferences */}
      <form onSubmit={onSubmit} className="ops-card atelier-sheen p-5 space-y-4 text-xs">
        <div className="relative z-10 flex items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-ink">Operator Profile & Alert Preferences</h3>
            <p className="text-[11px] text-ink-muted mt-0.5">
              Changes persist in PostgreSQL for your authenticated account.
            </p>
          </div>
          {operator && <Badge variant="accent">{roleBadgeText(operator.role)}</Badge>}
        </div>

        <div className="relative z-10 grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="pref-full-name" className="block text-ink-muted mb-1.5 font-medium">
              Display Name
            </label>
            <input
              id="pref-full-name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="ops-input text-xs"
              disabled={!profileEditable}
              required
            />
          </div>
          <div>
            <label htmlFor="pref-email" className="block text-ink-muted mb-1.5 font-medium">
              Email (read-only)
            </label>
            <input
              id="pref-email"
              value={operator?.email || ''}
              disabled
              className="ops-input text-xs opacity-65"
            />
          </div>
        </div>

        <div className="relative z-10 space-y-2.5 pt-1">
          <label className="flex items-center gap-2.5 text-ink cursor-pointer">
            <input
              type="checkbox"
              checked={inApp}
              disabled={!profileEditable}
              onChange={(e) => setInApp(e.target.checked)}
              className="rounded border-line-strong accent-[rgb(var(--accent))]"
            />
            Receive in-app notifications
          </label>
          <label className="flex items-center gap-2.5 text-ink cursor-pointer">
            <input
              type="checkbox"
              checked={smtp}
              disabled={!profileEditable}
              onChange={(e) => setSmtp(e.target.checked)}
              className="rounded border-line-strong accent-[rgb(var(--accent))]"
            />
            Enable local SMTP (Mailpit) delivery preference
          </label>
        </div>

        <div className="relative z-10">
          <label htmlFor="pref-min-severity" className="block text-ink-muted mb-1.5 font-medium">
            Minimum Alert Severity
          </label>
          <select
            id="pref-min-severity"
            value={minSeverity}
            disabled={!profileEditable}
            onChange={(e) => setMinSeverity(e.target.value as 'info' | 'warning' | 'critical')}
            className="ops-input text-xs w-48"
          >
            <option value="info">info</option>
            <option value="warning">warning</option>
            <option value="critical">critical</option>
          </select>
        </div>

        <div className="relative z-10 pt-1">
          <button
            type="submit"
            disabled={saveMut.isPending || !profileEditable}
            className="ops-btn-primary text-xs"
          >
            <Save className="h-3.5 w-3.5" />
            {!profileEditable
              ? isEvalWorkspace
                ? 'Read-only in Admin Demo'
                : 'Read-only in Demo Workspace'
              : saveMut.isPending
                ? 'Saving...'
                : 'Save Preferences'}
          </button>
        </div>
      </form>

      {/* Isolated Admin Demo Workspace Controls */}
      {isEvalWorkspace && (
        <section className="ops-card atelier-sheen p-5 space-y-3 text-xs border-accent/30">
          <div className="relative z-10 flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-accent-ink" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-ink">Evaluation Workspace</h3>
                <Badge variant="accent">Isolated</Badge>
              </div>
              <p className="text-[11px] text-ink-muted max-w-lg leading-relaxed">
                This sandbox is strictly scoped to your session. Resolving incidents, creating rules, or running
                Chaos Lab scenarios never affects protected owner data or other evaluators.
                {operator?.workspace_expires_at && (
                  <>
                    {' '}Session expires{' '}
                    <span className="font-mono text-ink">
                      {new Date(operator.workspace_expires_at).toLocaleTimeString([], {
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                    .
                  </>
                )}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setResetOpen(true)}
              disabled={resetMut.isPending}
              className="ops-btn-secondary text-xs border-accent/40 hover:border-accent"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              {resetMut.isPending ? 'Resetting...' : 'Reset Demo Workspace'}
            </button>
          </div>
        </section>
      )}

      <Modal
        open={resetOpen}
        onClose={() => !resetMut.isPending && setResetOpen(false)}
        title="Reset Demo Workspace"
      >
        <div className="space-y-4 text-xs">
          <p className="text-ink-muted leading-relaxed">
            This will restore <strong className="text-ink">only your current evaluation workspace</strong> to its
            initial dataset (5 devices, 4 rules, sample open/acknowledged/resolved incidents, and retryable job).
            Protected owner records and other evaluation sessions will remain untouched.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setResetOpen(false)}
              disabled={resetMut.isPending}
              className="ops-btn-secondary text-xs"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => resetMut.mutate()}
              disabled={resetMut.isPending}
              className="ops-btn-champagne text-xs font-semibold"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              {resetMut.isPending ? 'Resetting...' : 'Confirm Reset'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  )
}

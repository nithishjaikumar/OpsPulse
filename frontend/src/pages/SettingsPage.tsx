import { useState, type FormEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Sun, Moon, Save } from 'lucide-react'
import { apiFetch } from '@/api/client'
import { useAppStore } from '@/stores/appStore'
import type { Operator } from '@/types/api'

export default function SettingsPage() {
  const operator = useAppStore((s) => s.operator)
  const accessToken = useAppStore((s) => s.accessToken)
  const setAuth = useAppStore((s) => s.setAuth)
  const theme = useAppStore((s) => s.theme)
  const toggleTheme = useAppStore((s) => s.toggleTheme)
  const addToast = useAppStore((s) => s.addToast)

  const [fullName, setFullName] = useState(operator?.full_name || '')
  const [inApp, setInApp] = useState(operator?.notification_preferences.in_app ?? true)
  const [smtp, setSmtp] = useState(operator?.notification_preferences.smtp ?? false)
  const [minSeverity, setMinSeverity] = useState<'info' | 'warning' | 'critical'>(
    operator?.notification_preferences.min_severity || 'info',
  )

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
  })

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    saveMut.mutate()
  }

  return (
    <div className="space-y-4 max-w-2xl mx-auto">
      <div>
        <h2 className="text-base font-semibold text-ink">Settings</h2>
        <p className="text-xs text-ink-muted">
          Persisted operator profile, notification preferences, and display theme.
        </p>
      </div>

      <div className="ops-card p-5 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-ink">Appearance</h3>
          <p className="text-xs text-ink-muted">Switch between enterprise dark charcoal and crisp light mode.</p>
        </div>
        <button onClick={toggleTheme} className="ops-btn-secondary text-xs">
          {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          {theme === 'dark' ? 'Switch to Light' : 'Switch to Dark'}
        </button>
      </div>

      <form onSubmit={onSubmit} className="ops-card p-5 space-y-4 text-xs">
        <h3 className="text-sm font-semibold text-ink">Operator Profile & Alert Preferences</h3>
        <div>
          <label className="block text-ink-muted mb-1">Full Name</label>
          <input value={fullName} onChange={(e) => setFullName(e.target.value)} className="ops-input text-xs" required />
        </div>
        <div>
          <label className="block text-ink-muted mb-1">Email (read-only)</label>
          <input value={operator?.email || ''} disabled className="ops-input text-xs opacity-60" />
        </div>
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-ink cursor-pointer">
            <input type="checkbox" checked={inApp} onChange={(e) => setInApp(e.target.checked)} />
            Receive in-app notifications
          </label>
          <label className="flex items-center gap-2 text-ink cursor-pointer">
            <input type="checkbox" checked={smtp} onChange={(e) => setSmtp(e.target.checked)} />
            Enable local SMTP (Mailpit) delivery preference
          </label>
        </div>
        <div>
          <label className="block text-ink-muted mb-1">Minimum Alert Severity</label>
          <select value={minSeverity} onChange={(e) => setMinSeverity(e.target.value as any)} className="ops-input text-xs w-48">
            <option value="info">info</option>
            <option value="warning">warning</option>
            <option value="critical">critical</option>
          </select>
        </div>
        <button type="submit" disabled={saveMut.isPending} className="ops-btn-primary text-xs">
          <Save className="h-3.5 w-3.5" /> {saveMut.isPending ? 'Saving...' : 'Save Preferences'}
        </button>
      </form>
    </div>
  )
}

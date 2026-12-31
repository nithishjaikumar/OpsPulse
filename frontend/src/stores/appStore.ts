import { create } from 'zustand'
import type { Operator, OpsEvent } from '@/types/api'

export type StreamStatus = 'connecting' | 'connected' | 'reconnecting' | 'offline'

export interface ToastMessage {
  id: string
  type: 'info' | 'success' | 'warning' | 'error'
  title: string
  description?: string
}

interface AppState {
  // Auth (access token held in memory only — refresh token is HttpOnly cookie)
  accessToken: string | null
  operator: Operator | null
  authReady: boolean
  setAuth: (token: string, operator: Operator) => void
  clearAuth: () => void
  setAuthReady: (ready: boolean) => void

  // UI & theme
  theme: 'dark' | 'light'
  toggleTheme: () => void
  sidebarCollapsed: boolean
  toggleSidebar: () => void
  commandOpen: boolean
  setCommandOpen: (open: boolean) => void

  // Real-time stream & bounded browser event buffer (max 150 items)
  streamStatus: StreamStatus
  setStreamStatus: (status: StreamStatus) => void
  lastSyncAt: string | null
  setLastSyncAt: (ts: string) => void
  livePaused: boolean
  setLivePaused: (paused: boolean) => void
  missedWhilePaused: number
  liveEvents: OpsEvent[]
  pushLiveEvents: (events: OpsEvent[]) => void
  clearLiveEvents: () => void

  // Toasts
  toasts: ToastMessage[]
  addToast: (toast: Omit<ToastMessage, 'id'>) => void
  removeToast: (id: string) => void
}

const initialTheme = (): 'dark' | 'light' => {
  try {
    const saved = localStorage.getItem('opspulse_theme')
    if (saved === 'light' || saved === 'dark') return saved
  } catch {
    // ignore
  }
  return 'dark'
}

const applyThemeClass = (theme: 'dark' | 'light') => {
  const root = document.documentElement
  if (theme === 'dark') root.classList.add('dark')
  else root.classList.remove('dark')
  try {
    localStorage.setItem('opspulse_theme', theme)
  } catch {
    // ignore
  }
}

export const useAppStore = create<AppState>((set) => {
  const startTheme = initialTheme()
  if (typeof document !== 'undefined') applyThemeClass(startTheme)

  return {
    accessToken: null,
    operator: null,
    authReady: false,
    setAuth: (accessToken, operator) => {
      try {
        localStorage.setItem('opspulse_session_hint', '1')
      } catch {
        // ignore
      }
      set({ accessToken, operator, authReady: true })
    },
    clearAuth: () => {
      try {
        localStorage.removeItem('opspulse_session_hint')
      } catch {
        // ignore
      }
      set({ accessToken: null, operator: null, authReady: true, liveEvents: [] })
    },
    setAuthReady: (authReady) => set({ authReady }),

    theme: startTheme,
    toggleTheme: () =>
      set((s) => {
        const next = s.theme === 'dark' ? 'light' : 'dark'
        applyThemeClass(next)
        return { theme: next }
      }),
    sidebarCollapsed: false,
    toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
    commandOpen: false,
    setCommandOpen: (commandOpen) => set({ commandOpen }),

    streamStatus: 'offline',
    setStreamStatus: (streamStatus) => set({ streamStatus }),
    lastSyncAt: null,
    setLastSyncAt: (lastSyncAt) => set({ lastSyncAt }),
    livePaused: false,
    setLivePaused: (livePaused) =>
      set((s) => ({ livePaused, missedWhilePaused: livePaused ? s.missedWhilePaused : 0 })),
    missedWhilePaused: 0,
    liveEvents: [],
    pushLiveEvents: (incoming) =>
      set((s) => {
        if (s.livePaused) {
          return { missedWhilePaused: s.missedWhilePaused + incoming.length }
        }
        const seen = new Set(s.liveEvents.map((e) => e.id))
        const fresh = incoming.filter((e) => !seen.has(e.id))
        if (!fresh.length) return s
        // Cap live browser buffer to 150 events to prevent memory growth
        const next = [...fresh, ...s.liveEvents].slice(0, 150)
        return { liveEvents: next }
      }),
    clearLiveEvents: () => set({ liveEvents: [] }),

    toasts: [],
    addToast: (toast) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      set((s) => ({ toasts: [...s.toasts.slice(-4), { ...toast, id }] }))
      window.setTimeout(() => {
        set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }))
      }, 4500)
    },
    removeToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  }
})

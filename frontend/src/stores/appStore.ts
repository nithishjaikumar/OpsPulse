import { create } from 'zustand'
import type { Operator, OpsEvent } from '@/types/api'

export type StreamStatus = 'connecting' | 'connected' | 'reconnecting' | 'offline'
export type ThemePreference = 'light' | 'dark'

export interface ToastMessage {
  id: string
  type: 'info' | 'success' | 'warning' | 'error'
  title: string
  description?: string
}

const THEME_STORAGE_KEY = 'opspulse_theme'
const SESSION_HINT_KEY = 'opspulse_session_hint'
const SIDEBAR_KEY = 'opspulse_sidebar_collapsed'

const initialThemePreference = (): ThemePreference => {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'light' || saved === 'dark') return saved
    // Safely migrate any previously stored 'system' (or unknown) value to Porcelain Light
    if (saved !== null) {
      localStorage.setItem(THEME_STORAGE_KEY, 'light')
    }
  } catch {
    // ignore storage errors
  }
  return 'light'
}

const initialSidebarCollapsed = (): boolean => {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === '1'
  } catch {
    return false
  }
}

const applyThemeToDom = (theme: ThemePreference): ThemePreference => {
  if (typeof document !== 'undefined') {
    const root = document.documentElement
    root.classList.toggle('dark', theme === 'dark')
    root.style.colorScheme = theme
  }
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // ignore
  }
  return theme
}

interface AppState {
  // Auth (access token held in memory only — refresh token is HttpOnly cookie)
  accessToken: string | null
  operator: Operator | null
  authReady: boolean
  setAuth: (token: string, operator: Operator) => void
  clearAuth: () => void
  setAuthReady: (ready: boolean) => void

  // Exactly two themes: Light (Porcelain Edition, default) and Dark (Obsidian Edition)
  themePreference: ThemePreference
  theme: ThemePreference
  setThemePreference: (pref: ThemePreference) => void
  toggleTheme: () => void

  // Navigation chrome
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
  addToast: (toast: Omit<ToastMessage, 'id'> & { id?: string }) => void
  removeToast: (id: string) => void
}

export const useAppStore = create<AppState>((set, get) => {
  const startTheme = applyThemeToDom(initialThemePreference())

  return {
    accessToken: null,
    operator: null,
    authReady: false,
    setAuth: (accessToken, operator) => {
      try {
        localStorage.setItem(SESSION_HINT_KEY, '1')
      } catch {
        // ignore
      }
      set({ accessToken, operator, authReady: true })
    },
    clearAuth: () => {
      try {
        localStorage.removeItem(SESSION_HINT_KEY)
      } catch {
        // ignore
      }
      set({ accessToken: null, operator: null, liveEvents: [], toasts: [] })
    },
    setAuthReady: (authReady) => set({ authReady }),

    themePreference: startTheme,
    theme: startTheme,
    setThemePreference: (pref) => {
      const applied = applyThemeToDom(pref === 'dark' ? 'dark' : 'light')
      set({ themePreference: applied, theme: applied })
    },
    toggleTheme: () => {
      const next: ThemePreference = get().theme === 'dark' ? 'light' : 'dark'
      const applied = applyThemeToDom(next)
      set({ themePreference: applied, theme: applied })
    },

    sidebarCollapsed: initialSidebarCollapsed(),
    toggleSidebar: () =>
      set((s) => {
        const next = !s.sidebarCollapsed
        try {
          localStorage.setItem(SIDEBAR_KEY, next ? '1' : '0')
        } catch {
          // ignore
        }
        return { sidebarCollapsed: next }
      }),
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
        const next = [...fresh, ...s.liveEvents].slice(0, 150)
        return { liveEvents: next }
      }),
    clearLiveEvents: () => set({ liveEvents: [] }),

    toasts: [],
    addToast: (toast) => {
      const id = toast.id || `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      set((s) => {
        const exists = s.toasts.some((t) => t.id === id)
        if (exists) {
          return { toasts: s.toasts.map((t) => (t.id === id ? { ...toast, id } : t)) }
        }
        return { toasts: [...s.toasts.slice(-4), { ...toast, id }] }
      })
      window.setTimeout(() => {
        set((s) => {
          const cur = s.toasts.find((t) => t.id === id)
          // Keep in-flight pending toast visible until replaced by confirmation/error
          if (cur && cur.type === 'info' && cur.description === 'Syncing with server...') {
            return s
          }
          return { toasts: s.toasts.filter((t) => t.id !== id) }
        })
      }, 4500)
    },
    removeToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  }
})

export { SESSION_HINT_KEY, THEME_STORAGE_KEY }

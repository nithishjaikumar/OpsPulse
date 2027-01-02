import { create } from 'zustand'
import type { Operator, OpsEvent } from '@/types/api'

export type StreamStatus = 'connecting' | 'connected' | 'reconnecting' | 'offline'
export type ThemePreference = 'light' | 'dark' | 'system'

export interface ToastMessage {
  id: string
  type: 'info' | 'success' | 'warning' | 'error'
  title: string
  description?: string
}

const THEME_STORAGE_KEY = 'atelier_theme_pref'
const SESSION_HINT_KEY = 'atelier_session_hint'
const SIDEBAR_KEY = 'atelier_sidebar_collapsed'

export const resolveEffectiveTheme = (pref: ThemePreference): 'light' | 'dark' => {
  if (pref === 'light' || pref === 'dark') return pref
  if (typeof window !== 'undefined' && window.matchMedia) {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  }
  return 'light'
}

const initialThemePreference = (): ThemePreference => {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY)
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved
  } catch {
    // ignore storage errors
  }
  // Porcelain Edition (light) is the default for first-time users
  return 'light'
}

const initialSidebarCollapsed = (): boolean => {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === '1'
  } catch {
    return false
  }
}

const applyThemeToDom = (pref: ThemePreference): 'light' | 'dark' => {
  const effective = resolveEffectiveTheme(pref)
  if (typeof document !== 'undefined') {
    const root = document.documentElement
    root.classList.toggle('dark', effective === 'dark')
    root.style.colorScheme = effective
  }
  try {
    localStorage.setItem(THEME_STORAGE_KEY, pref)
  } catch {
    // ignore
  }
  return effective
}

interface AppState {
  // Auth (access token held in memory only — refresh token is HttpOnly cookie)
  accessToken: string | null
  operator: Operator | null
  authReady: boolean
  setAuth: (token: string, operator: Operator) => void
  clearAuth: () => void
  setAuthReady: (ready: boolean) => void

  // Atelier 3-way theme system (Porcelain light default / Obsidian dark / System)
  themePreference: ThemePreference
  theme: 'light' | 'dark'
  setThemePreference: (pref: ThemePreference) => void
  toggleTheme: () => void
  syncSystemTheme: () => void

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
  addToast: (toast: Omit<ToastMessage, 'id'>) => void
  removeToast: (id: string) => void
}

export const useAppStore = create<AppState>((set, get) => {
  const startPref = initialThemePreference()
  const startEffective = applyThemeToDom(startPref)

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
      set({ accessToken: null, operator: null, liveEvents: [] })
    },
    setAuthReady: (authReady) => set({ authReady }),

    themePreference: startPref,
    theme: startEffective,
    setThemePreference: (pref) => {
      const effective = applyThemeToDom(pref)
      set({ themePreference: pref, theme: effective })
    },
    toggleTheme: () => {
      const next: ThemePreference = get().theme === 'dark' ? 'light' : 'dark'
      const effective = applyThemeToDom(next)
      set({ themePreference: next, theme: effective })
    },
    syncSystemTheme: () => {
      if (get().themePreference === 'system') {
        set({ theme: applyThemeToDom('system') })
      }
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
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      set((s) => ({ toasts: [...s.toasts.slice(-4), { ...toast, id }] }))
      window.setTimeout(() => {
        set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }))
      }, 4500)
    },
    removeToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  }
})

export { SESSION_HINT_KEY, THEME_STORAGE_KEY }

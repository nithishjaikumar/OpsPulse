import { useAppStore } from '@/stores/appStore'
import type { TokenResponse } from '@/types/api'

// Route API requests same-origin by default:
//   - Local dev: Vite dev/preview proxy forwards /api/* -> http://127.0.0.1:8000
//   - Production: Cloudflare Pages Functions proxy forwards /api/* -> Render backend
// Opt in to direct cross-origin API calls only with VITE_FORCE_DIRECT_API=true.
const API_BASE =
  import.meta.env.VITE_FORCE_DIRECT_API === 'true'
    ? (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') || ''
    : ''

export class ApiError extends Error {
  status: number
  code?: string
  details?: any

  constructor(message: string, status: number, code?: string, details?: any) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

// Single-flight refresh lock to prevent refresh-token storms across parallel queries
let refreshPromise: Promise<string | null> | null = null

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise
  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
      })
      if (!res.ok) {
        useAppStore.getState().clearAuth()
        return null
      }
      const data: TokenResponse = await res.json()
      useAppStore.getState().setAuth(data.access_token, data.operator)
      return data.access_token
    } catch {
      return null
    } finally {
      refreshPromise = null
    }
  })()
  return refreshPromise
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & { skipAuthRetry?: boolean } = {},
): Promise<T> {
  const { skipAuthRetry, headers, ...rest } = options
  const token = useAppStore.getState().accessToken

  const mergedHeaders = new Headers(headers)
  if (!mergedHeaders.has('Content-Type') && rest.body && typeof rest.body === 'string') {
    mergedHeaders.set('Content-Type', 'application/json')
  }
  if (token) {
    mergedHeaders.set('Authorization', `Bearer ${token}`)
  }

  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...rest,
      headers: mergedHeaders,
      credentials: 'include',
    })
  } catch {
    throw new ApiError('Network error — unable to reach OpsPulse API server.', 0, 'NETWORK_ERROR')
  }

  if (res.status === 401 && !skipAuthRetry && !path.includes('/auth/login') && !path.includes('/auth/refresh')) {
    const newToken = await refreshAccessToken()
    if (newToken) {
      mergedHeaders.set('Authorization', `Bearer ${newToken}`)
      res = await fetch(`${API_BASE}${path}`, {
        ...rest,
        headers: mergedHeaders,
        credentials: 'include',
      })
    }
  }

  if (!res.ok) {
    let body: any = null
    try {
      body = await res.json()
    } catch {
      // ignore non-json error bodies
    }
    const msg = body?.message || body?.detail || `Request failed (${res.status})`
    throw new ApiError(msg, res.status, body?.error || body?.code, body?.details)
  }

  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function getApiBase(): string {
  return API_BASE
}

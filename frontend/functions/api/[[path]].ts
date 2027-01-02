/**
 * Cloudflare Pages Functions same-origin API proxy for OpsPulse.
 *
 * Architecture:
 *   Browser -> https://opspulse-e8x.pages.dev/api/*
 *           -> Pages Function (same-origin, zero extra cost)
 *           -> https://opspulse-api-gh2m.onrender.com/api/*
 *           -> Neon PostgreSQL
 *
 * Security guarantees:
 *   - Strictly allowlisted upstream host (no open proxy).
 *   - Rejects path traversal, backslash, protocol-relative, and non-/api/ paths.
 *   - CSRF Origin check on state-changing cookie-based requests.
 *   - Preserves multiple Set-Cookie headers via getSetCookie().
 *   - Rewrites upstream SameSite=None cookies to first-party HttpOnly; Secure; SameSite=Lax
 *     and strips any upstream Domain= attribute so cookies stay host-only on the frontend origin.
 *   - Never logs cookies, Authorization headers, OAuth codes, tokens, or request bodies.
 *   - Streams SSE (/api/v1/stream) directly without buffering and forwards disconnect signal.
 */

const DEFAULT_UPSTREAM_ORIGIN = 'https://opspulse-api-gh2m.onrender.com'
const ALLOWED_UPSTREAM_HOSTS = new Set([
  'opspulse-api-sg.onrender.com',
  'opspulse-api-gh2m.onrender.com',
])

const HOP_BY_HOP_REQUEST_HEADERS = new Set([
  'host',
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'content-length',
  'cf-connecting-ip',
  'cf-ipcountry',
  'cf-ray',
  'cf-visitor',
  'cf-ew-via',
  'cdn-loop',
])

const HOP_BY_HOP_RESPONSE_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'content-length',
  'set-cookie',
])

const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

interface Env {
  API_ORIGIN?: string
}

interface PagesContext {
  request: Request
  env: Env
}

export function resolveUpstreamOrigin(envOrigin?: string): string {
  const candidate = (envOrigin || DEFAULT_UPSTREAM_ORIGIN).trim().replace(/\/$/, '')
  let parsed: URL
  try {
    parsed = new URL(candidate)
  } catch {
    throw new Error('Invalid upstream API_ORIGIN configuration.')
  }
  if (parsed.protocol !== 'https:' || !ALLOWED_UPSTREAM_HOSTS.has(parsed.hostname)) {
    throw new Error('Disallowed upstream API_ORIGIN host.')
  }
  return parsed.origin
}

export function isSafeApiPath(pathname: string): boolean {
  if (!pathname.startsWith('/api/')) return false
  if (pathname.includes('//') || pathname.includes('..') || pathname.includes('\\')) return false
  if (pathname.includes('\0') || pathname.includes('\r') || pathname.includes('\n')) return false
  return true
}

export function rewriteSetCookieForFirstParty(rawCookie: string): string {
  const segments = rawCookie
    .split(';')
    .map((s) => s.trim())
    .filter((s) => s.length > 0)
  if (segments.length === 0) return rawCookie

  const out: string[] = [segments[0]]
  let hasSameSite = false
  let hasSecure = false
  let hasHttpOnly = false

  for (let i = 1; i < segments.length; i++) {
    const part = segments[i]
    const lower = part.toLowerCase()
    if (lower.startsWith('domain=')) {
      // Host-only cookie bound strictly to the Cloudflare Pages frontend origin
      continue
    }
    if (lower === 'partitioned') {
      continue
    }
    if (lower.startsWith('samesite=')) {
      hasSameSite = true
      const val = part.slice('samesite='.length).trim().toLowerCase()
      out.push(val === 'strict' ? 'SameSite=Strict' : 'SameSite=Lax')
      continue
    }
    if (lower === 'secure') {
      hasSecure = true
      out.push('Secure')
      continue
    }
    if (lower === 'httponly') {
      hasHttpOnly = true
      out.push('HttpOnly')
      continue
    }
    out.push(part)
  }

  if (!hasSameSite) out.push('SameSite=Lax')
  if (!hasSecure) out.push('Secure')
  if (!hasHttpOnly && /^opspulse_(access|refresh)=/i.test(segments[0])) out.push('HttpOnly')
  return out.join('; ')
}

export function getSetCookies(headers: Headers): string[] {
  const anyHeaders = headers as Headers & { getSetCookie?: () => string[] }
  if (typeof anyHeaders.getSetCookie === 'function') {
    return anyHeaders.getSetCookie()
  }
  const single = headers.get('set-cookie')
  return single ? [single] : []
}

export async function onRequest(context: PagesContext): Promise<Response> {
  const { request, env } = context
  const incomingUrl = new URL(request.url)

  if (!isSafeApiPath(incomingUrl.pathname)) {
    return new Response(JSON.stringify({ error: 'BAD_REQUEST', message: 'Invalid API path.' }), {
      status: 400,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  // CSRF defense-in-depth for cookie-authenticated mutations (device key ingestion exempted)
  if (MUTATING_METHODS.has(request.method.toUpperCase()) && !request.headers.get('X-Device-Key')) {
    const originHeader = request.headers.get('Origin')
    if (originHeader && originHeader !== incomingUrl.origin) {
      return new Response(
        JSON.stringify({ error: 'CSRF_ORIGIN_MISMATCH', message: 'Cross-origin mutation rejected.' }),
        {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        },
      )
    }
  }

  let upstreamOrigin: string
  try {
    upstreamOrigin = resolveUpstreamOrigin(env?.API_ORIGIN)
  } catch {
    return new Response(
      JSON.stringify({ error: 'PROXY_CONFIG_ERROR', message: 'Upstream proxy misconfigured.' }),
      {
        status: 500,
        headers: { 'Content-Type': 'application/json' },
      },
    )
  }

  const upstreamUrl = new URL(incomingUrl.pathname + incomingUrl.search, upstreamOrigin)
  if (upstreamUrl.origin !== upstreamOrigin) {
    return new Response(JSON.stringify({ error: 'BAD_REQUEST', message: 'Disallowed target URL.' }), {
      status: 400,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  const forwardHeaders = new Headers()
  request.headers.forEach((value, key) => {
    if (!HOP_BY_HOP_REQUEST_HEADERS.has(key.toLowerCase())) {
      forwardHeaders.set(key, value)
    }
  })
  forwardHeaders.set('X-Forwarded-Host', incomingUrl.host)
  forwardHeaders.set('X-Forwarded-Proto', incomingUrl.protocol.replace(':', ''))
  // Match backend origin allowlist cleanly when forwarding same-origin requests
  if (request.headers.get('Origin')) {
    forwardHeaders.set('Origin', incomingUrl.origin)
  }

  const hasBody = !['GET', 'HEAD'].includes(request.method.toUpperCase())
  const isSse = incomingUrl.pathname === '/api/v1/stream' || incomingUrl.pathname.endsWith('/stream')

  let upstreamResp: Response
  try {
    upstreamResp = await fetch(upstreamUrl.toString(), {
      method: request.method,
      headers: forwardHeaders,
      body: hasBody ? request.body : undefined,
      redirect: 'manual',
      signal: request.signal,
    })
  } catch {
    return new Response(
      JSON.stringify({
        error: 'UPSTREAM_UNAVAILABLE',
        message: 'OpsPulse API is waking up or temporarily unreachable. Please retry shortly.',
      }),
      {
        status: 502,
        headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
      },
    )
  }

  const respHeaders = new Headers()
  upstreamResp.headers.forEach((value, key) => {
    const lower = key.toLowerCase()
    if (HOP_BY_HOP_RESPONSE_HEADERS.has(lower)) return
    // Strip upstream CORS headers because responses are now strictly same-origin
    if (lower.startsWith('access-control-')) return
    respHeaders.set(key, value)
  })

  // Copy every Set-Cookie header individually and rewrite to first-party SameSite=Lax
  for (const rawCookie of getSetCookies(upstreamResp.headers)) {
    respHeaders.append('Set-Cookie', rewriteSetCookieForFirstParty(rawCookie))
  }

  // Rewrite any accidental upstream-origin redirect back to the frontend origin
  const loc = upstreamResp.headers.get('Location')
  if (loc && loc.startsWith(upstreamOrigin + '/')) {
    respHeaders.set('Location', incomingUrl.origin + loc.slice(upstreamOrigin.length))
  }

  const contentType = (upstreamResp.headers.get('Content-Type') || '').toLowerCase()
  if (isSse || contentType.includes('text/event-stream')) {
    respHeaders.set('Cache-Control', 'no-cache, no-transform')
    respHeaders.set('X-Accel-Buffering', 'no')
  }

  return new Response(upstreamResp.body, {
    status: upstreamResp.status,
    statusText: upstreamResp.statusText,
    headers: respHeaders,
  })
}

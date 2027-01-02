/**
 * Security & correctness unit tests for the Cloudflare Pages Functions same-origin API proxy.
 * Uses Node's built-in test runner and native TypeScript stripping (zero extra dependencies).
 */

import test from 'node:test'
import assert from 'node:assert/strict'
import {
  isSafeApiPath,
  onRequest,
  resolveUpstreamOrigin,
  rewriteSetCookieForFirstParty,
} from '../functions/api/[[path]].ts'

test('resolveUpstreamOrigin allows only allowlisted HTTPS upstream', () => {
  assert.equal(resolveUpstreamOrigin(), 'https://opspulse-api-gh2m.onrender.com')
  assert.equal(
    resolveUpstreamOrigin('https://opspulse-api-sg.onrender.com/'),
    'https://opspulse-api-sg.onrender.com',
  )
  assert.equal(
    resolveUpstreamOrigin('https://opspulse-api-gh2m.onrender.com/'),
    'https://opspulse-api-gh2m.onrender.com',
  )
  assert.throws(() => resolveUpstreamOrigin('https://evil.example.com'))
  assert.throws(() => resolveUpstreamOrigin('http://opspulse-api-sg.onrender.com'))
  assert.throws(() => resolveUpstreamOrigin('http://opspulse-api-gh2m.onrender.com'))
  assert.throws(() => resolveUpstreamOrigin('not-a-url'))
})

test('isSafeApiPath blocks traversal, protocol-relative, backslash, and non-api paths', () => {
  assert.equal(isSafeApiPath('/api/v1/auth/google/callback'), true)
  assert.equal(isSafeApiPath('/api/v1/stream'), true)
  assert.equal(isSafeApiPath('/api/v1/events/batch'), true)
  assert.equal(isSafeApiPath('/health/ready'), false)
  assert.equal(isSafeApiPath('/api/../admin'), false)
  assert.equal(isSafeApiPath('//evil.com/api/v1/auth/me'), false)
  assert.equal(isSafeApiPath('/api/v1\\events'), false)
  assert.equal(isSafeApiPath('/api/v1/test\0'), false)
})

test('rewriteSetCookieForFirstParty converts SameSite=None to Lax, strips Domain, keeps HttpOnly/Secure', () => {
  const access =
    'opspulse_access=abc.def.ghi; Domain=opspulse-api-gh2m.onrender.com; HttpOnly; Max-Age=1800; Path=/; SameSite=none; Secure; Partitioned'
  const out = rewriteSetCookieForFirstParty(access)
  assert.ok(out.startsWith('opspulse_access=abc.def.ghi'))
  assert.ok(!out.toLowerCase().includes('domain='))
  assert.ok(!out.toLowerCase().includes('partitioned'))
  assert.ok(out.includes('SameSite=Lax'))
  assert.ok(out.includes('HttpOnly'))
  assert.ok(out.includes('Secure'))
  assert.ok(out.includes('Path=/'))
  assert.ok(out.includes('Max-Age=1800'))

  // Logout Max-Age=0 deletion cookie preserves attributes cleanly
  const cleared = rewriteSetCookieForFirstParty(
    'opspulse_refresh=""; HttpOnly; Max-Age=0; Path=/api/v1/auth; SameSite=none; Secure',
  )
  assert.ok(cleared.includes('Max-Age=0'))
  assert.ok(cleared.includes('SameSite=Lax'))
  assert.ok(cleared.includes('HttpOnly'))
  assert.ok(cleared.includes('Secure'))
  assert.ok(cleared.includes('Path=/api/v1/auth'))
})

test('onRequest rejects unsafe paths and cross-origin CSRF mutations', async () => {
  const badPathResp = await onRequest({
    request: new Request('https://opspulse-e8x.pages.dev/api/../secret'),
    env: {},
  })
  assert.equal(badPathResp.status, 400)

  const csrfResp = await onRequest({
    request: new Request('https://opspulse-e8x.pages.dev/api/v1/rules', {
      method: 'POST',
      headers: {
        Origin: 'https://attacker.example',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({}),
    }),
    env: {},
  })
  assert.equal(csrfResp.status, 403)
})

test('onRequest preserves multiple Set-Cookie headers on OAuth 302 redirect and streams SSE without buffering', async () => {
  const origFetch = globalThis.fetch
  try {
    // 1. Mock OAuth callback 302 with two Set-Cookie headers
    globalThis.fetch = async (url, init) => {
      assert.equal(String(url), 'https://opspulse-api-gh2m.onrender.com/api/v1/auth/google/callback?code=c1&state=s1')
      assert.equal(init.redirect, 'manual')
      const headers = new Headers({
        Location: 'https://opspulse-e8x.pages.dev/?oauth=ok',
        'Access-Control-Allow-Origin': 'https://opspulse-e8x.pages.dev',
      })
      headers.append('Set-Cookie', 'opspulse_access=t1; HttpOnly; Path=/; SameSite=none; Secure')
      headers.append('Set-Cookie', 'opspulse_refresh=r1; HttpOnly; Path=/api/v1/auth; SameSite=none; Secure')
      return new Response(null, { status: 302, headers })
    }

    const oauthResp = await onRequest({
      request: new Request('https://opspulse-e8x.pages.dev/api/v1/auth/google/callback?code=c1&state=s1'),
      env: {},
    })
    assert.equal(oauthResp.status, 302)
    assert.equal(oauthResp.headers.get('location'), 'https://opspulse-e8x.pages.dev/?oauth=ok')
    assert.equal(oauthResp.headers.get('access-control-allow-origin'), null)
    const cookies = oauthResp.headers.getSetCookie()
    assert.equal(cookies.length, 2)
    assert.ok(cookies[0].includes('opspulse_access=t1') && cookies[0].includes('SameSite=Lax'))
    assert.ok(cookies[1].includes('opspulse_refresh=r1') && cookies[1].includes('SameSite=Lax') && cookies[1].includes('Path=/api/v1/auth'))

    // 2. Mock SSE stream pass-through
    globalThis.fetch = async () =>
      new Response('event: message\ndata: {"topic":"stream.connected"}\n\n', {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
      })
    const sseResp = await onRequest({
      request: new Request('https://opspulse-e8x.pages.dev/api/v1/stream'),
      env: {},
    })
    assert.equal(sseResp.status, 200)
    assert.equal(sseResp.headers.get('cache-control'), 'no-cache, no-transform')
    assert.equal(sseResp.headers.get('x-accel-buffering'), 'no')
    const text = await sseResp.text()
    assert.ok(text.includes('stream.connected'))

    // 3. Mock device-key ingestion exempt from browser Origin CSRF check
    globalThis.fetch = async () => new Response(JSON.stringify({ status: 'accepted' }), { status: 202 })
    const devResp = await onRequest({
      request: new Request('https://opspulse-e8x.pages.dev/api/v1/events', {
        method: 'POST',
        headers: { 'X-Device-Key': 'opk_test', Origin: 'https://device-client.example' },
        body: '{}',
      }),
      env: {},
    })
    assert.equal(devResp.status, 202)
  } finally {
    globalThis.fetch = origFetch
  }
})

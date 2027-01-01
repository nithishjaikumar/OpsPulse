# Zero-Cost Public Deployment Architecture (Verified 2026 Free Tiers)

## Recommended Public Demo Topology (₹0 / \$0, No Credit Card Required)

| Layer | Provider | Free Tier Limits | Why Selected | Trade-off / Caveat |
|---|---|---|---|---|
| **Frontend** | **Cloudflare Pages** | Unlimited bandwidth, global CDN, auto HTTPS, no CC | Zero bandwidth risk, instant SPA deploys | Static assets only (proxies API via `VITE_API_BASE_URL`) |
| **Backend API + Embedded Worker** | **Render Free Web Service** | Free HTTPS subdomain, Docker/Python FastAPI, no CC | Supports long-lived SSE & Python runtime | Spins down after 15m idle (~50s cold wake); `RUN_EMBEDDED_WORKER=true` runs bounded worker inside API lifespan |
| **PostgreSQL Database** | **Neon Serverless Postgres** | Permanent free tier, 0.5–1 GB storage, 100 CU-hrs/mo, `pg_trgm`, no CC | Avoids Render Postgres 30-day expiry | Auto-suspends after 5m idle (~1s wake) |

## Rejected / Deferred Free Providers & Technologies
- **Render Native Free Postgres:** Expires after 30 days (not suitable for permanent demo).
- **Redis / Valkey (Upstash):** Deferred in the current prototype because measured PostgreSQL latencies (`11.69 ms` single-ingest p50, `914 ms` login→dashboard) comfortably meet targets with zero extra service complexity. Recommended when scaling to multi-replica distributed rate limiting or hot-key caching.
- **Eclipse Mosquitto (MQTT):** Deferred from the default Windows laptop & free public web profile to avoid an extra broker daemon. HTTP + batch ingestion with SQLite WAL offline buffering already provides explicit durable acceptance semantics.
- **Elasticsearch / OpenSearch:** Unnecessary at current scale — PostgreSQL `pg_trgm` GIN trigram indexes provide typo-tolerant fuzzy search inside the authoritative database.
- **Kafka / Kubernetes / Cassandra / MongoDB / Microservices:** Explicitly avoided per assignment guidance favoring a smaller, reliable, well-reasoned architecture.

## Public Demo Profile Differences vs. Local Full Profile
- Local profile runs separate `api` + `worker` + `simulator` processes against local portable PostgreSQL 16.
- Public demo profile uses `RUN_EMBEDDED_WORKER=true`, `RUN_EMBEDDED_SIMULATOR=true` (self-seeding 10 devices + 5 rules with zero laptop dependency), `SEED_KNOWN_LOCAL_ADMIN=false`, short-lived restricted `demo` sessions, and hides destructive failure-injection scenarios from non-admin/demo roles.
- **Deployed Production URLs (₹0 / \$0 total cost):**
  - Frontend + Same-Origin Proxy (Cloudflare Pages + Functions): `https://opspulse-e8x.pages.dev` (`/api/*` proxied transparently to Render; first-party `HttpOnly; Secure; SameSite=Lax` cookies; SSE pass-through with no buffering)
  - Backend (Render Free Web Service): `https://opspulse-api-gh2m.onrender.com` (Swagger: `/docs`, Prometheus: `/metrics`)
  - Database (Neon Free Serverless PostgreSQL 16, Singapore `ap-southeast-1`): `neondb` (`pg_trgm` enabled)
  - External Availability Monitoring (UptimeRobot Free Plan, 5-min probes, email alerts):
    - `OpsPulse Backend`: `https://opspulse-api-gh2m.onrender.com/health/ready` (`Up`)
    - `OpsPulse Frontend`: `https://opspulse-e8x.pages.dev` (`Up`)
  - Source & CI: `https://github.com/nithishjaikumar/OpsPulse`
- **Cloudflare Pages Functions Limits (Free Tier):** 100,000 requests/day, 10 ms CPU time per request (proxied I/O waiting does not count toward CPU time). Edge-recycled long-lived SSE streams reconnect automatically via `useSSE` exponential backoff and REST reconciliation.
- **Measured Cross-Region Latency Note:** Render free compute and Neon Singapore sit in different regions. Batching `system/metrics` (18 → 3 round-trips), `system/health` (6 → 2), and `intelligence/anomalies` (11 → 2 window query) cut live `system/metrics` latency from `7288 ms` / `4319 ms` down to **`1805–2501 ms`**.
- Blueprint: [render.yaml](../render.yaml).

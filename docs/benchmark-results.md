# Benchmark Results (Second-Stage Verified, Post-Deadlock Fix)

## Environment
- **OS**: Windows (local laptop)
- **Hardware**: Intel Core i5 class, **7.82 GB RAM**
- **Database**: Portable PostgreSQL 16.13 (`shared_buffers=64MB`, `max_connections=40`)
- **API**: FastAPI + Uvicorn (single worker)
- **Worker**: Standalone Python asyncio process (`worker_concurrency=4`, `worker_batch_size=10`)
- **Benchmark Script**: `scripts/benchmark/benchmark_ops.py`
- **Timestamp**: `2026-12-31T19:01:11Z`

## API & Concurrency Benchmarks

| Workload | Requests / Events | Accepted / Failed | Throughput | p50 | p95 | p99 | Target |
|---|---|---|---|---|---|---|---|
| **Login API (Argon2id)** | 5 | 5 / 0 | — | 49.15 ms | **79.93 ms** | — | ≤ 500 ms |
| **Single-Event Ingestion (10 devices)** | 100 | 100 / 0 | — | 11.69 ms | **14.04 ms** | 19.55 ms | ≤ 200 ms |
| **Batch Ingestion (4 × 50 events)** | 200 | 200 / 0 | **180.5 EPS** | 291.88 ms / batch | **300.70 ms / batch** | — | Durable 0-loss |
| **Concurrent Burst (concurrency 15)** | 300 | **300 / 0** | **78.4 EPS** | 144.97 ms | **357.56 ms** | 471.15 ms | 0 deadlocks / 0 loss |
| **Concurrent Duplicate Race (20×)** | 20 | 1 accepted / 19 dupes | — | — | — | — | 0 duplicate rows |
| **Worker Queue Drain** | 600+ queued | depth → **0** | — | — | — | — | **1.6 s** |

> **Real concurrency bug caught & fixed during stage-2 benchmarking:** Expanding the burst from 100 to 300 concurrent requests exposed a PostgreSQL `KEY SHARE → FOR UPDATE` upgrade deadlock in `backend/app/services/event_ingestion.py`. Fixed by acquiring `SELECT ... FROM devices FOR UPDATE` strictly *before* `INSERT INTO events`, eliminating the lock-order cycle (300/300 accepted, 0 deadlocks).

## Real Browser Performance (Playwright + Installed Chrome)
- **Login page load:** `713.2 ms`
- **Login click → Dashboard KPIs rendered:** `411.6 ms` (idle) / `914.4 ms` (under concurrent load)
- **SSE Live stream connected:** `true`
- **JS Heap after touring all 12 pages:** `17.34 MB`
- **Navigation timings (warm SPA):**
  - `devices`: `284.4 ms` · `device_detail`: `805.9 ms` · `events`: `210.3 ms` · `incidents`: `152.2 ms`
  - `rules`: `126.6 ms` · `chaos`: `461.2 ms` · `health`: `94.4 ms` · `notifications`: `103.6 ms` · `settings`: `75.4 ms`
- **Console errors / Page errors / Failed API requests:** `0 / 0 / 0`
- **Horizontal overflow (`1440px`, `768px`, `390px`):** None

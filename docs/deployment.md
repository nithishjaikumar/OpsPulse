# Production Deployment Guide

OpsPulse is delivered as a zero-cost locally runnable prototype. This document outlines how the exact same modular monolith scales for a production client deployment.

## Recommended Production Topology

1. **TLS & Reverse Proxy**: Deploy Nginx, Caddy, or a cloud Load Balancer terminating HTTPS (TLS 1.3). Set `COOKIE_SECURE=true`, restrict `CORS_ORIGINS`, and configure SSE proxy rules (`proxy_buffering off; proxy_read_timeout 3600s;`).
2. **Secrets Management**: Store `JWT_SECRET_KEY`, database credentials, and SMTP credentials in a managed secret manager (never `.env` files in Git). Rotate signing keys periodically.
3. **Managed PostgreSQL**: Upgrade from single local PostgreSQL to a managed HA instance with automated daily backups, Point-in-Time Recovery (PITR), and tested restore drills.
4. **Horizontal API & Worker Scaling**:
   - Run multiple stateless FastAPI API replicas behind the load balancer.
   - Run multiple independent worker processes — `SELECT ... FOR UPDATE SKIP LOCKED` already coordinates concurrent workers safely without code changes.
   - Add PgBouncer in transaction pooling mode to bound DB connections across replicas. (Keep a dedicated session-pooled connection for `LISTEN/NOTIFY`.)
5. **Event Partitioning & Retention**: Partition `events` and `rule_evaluations` monthly by `occurred_at` (PostgreSQL declarative partitioning) and archive cold partitions to object storage per client compliance requirements (e.g., 30–90 days hot).
6. **When to Introduce a Dedicated Message Broker**: Move event ingestion queueing from PostgreSQL to Kafka/RabbitMQ/NATS when sustained ingestion exceeds ~5,000–10,000 events/sec or when multiple independent downstream consumers (analytics warehouse, billing, ML) need replayable event streams.
7. **Centralized Observability**: Ship structured JSON logs to a log aggregator (Loki/OpenSearch/Datadog), scrape metrics via OpenTelemetry/Prometheus, and alert on `dead_letter_jobs > 0`, `oldest_pending_age_seconds > 30`, `active_event_workers == 0`, and DB pool saturation.
8. **Zero-Downtime Migrations**: Run expand-and-contract Alembic migrations as a pre-deploy step before rolling out updated API/worker containers.

# API Contracts Summary

Interactive OpenAPI/Swagger documentation is served live at `http://127.0.0.1:8000/docs` (and ReDoc at `/redoc`).

## Endpoint Groups

- **Health (Public)**: `GET /health/live`, `GET /health/ready`
- **Auth (`/api/v1/auth`)**: `POST /login`, `POST /refresh`, `POST /logout`, `GET /me`, `PATCH /me/preferences`, `GET /operators`
- **Devices (`/api/v1/devices`)**: `GET ""`, `GET /facets`, `POST ""`, `GET /{device_id}`, `PATCH /{device_id}`, `POST /{device_id}/rotate-key`, `GET /{device_id}/history`, `GET /{device_id}/telemetry`
- **Events (`/api/v1/events`)**:
  - `POST ""` (Header `X-Device-Key`; returns `202` accepted, `200` duplicate, `409` conflict, `422` validation error)
  - `POST /batch` (per-event savepoint validation & dedup)
  - `GET ""` (paginated & filterable)
  - `GET /export` (CSV export)
  - `GET /{row_id}/journey` (full lifecycle stages & explainable rule evaluations)
- **Rules (`/api/v1/rules`)**: `GET ""`, `POST ""`, `PATCH /{rule_id}`, `POST /{rule_id}/toggle`, `POST /dry-run`, `GET /{rule_id}/evaluations`
- **Incidents (`/api/v1/incidents`)**: `GET ""`, `GET /export`, `GET /{incident_id}`, `POST /{incident_id}/acknowledge`, `POST /{incident_id}/resolve`
- **Notifications (`/api/v1/notifications`)**: `GET ""`, `GET /unread-count`, `POST /{id}/read`, `POST /read-all`, `GET /outbox`, `POST /outbox/{id}/retry`
- **System (`/api/v1/system`)**: `GET /health`, `GET /metrics`, `GET /jobs`, `POST /jobs/{id}/retry`, `GET /activity`, `GET/PUT /settings/notification-mode`, `GET /search`
- **Chaos Lab (`/api/v1/simulation`, `DEMO_MODE=true` + write role)**: `GET /scenarios`, `POST /run/{scenario_id}`
- **Realtime (`/api/v1/stream`)**: Authenticated SSE stream with `heartbeat` comments and `pg_notify` topics (`event.accepted`, `event.processed`, `device.status_changed`, `incident.created`, `incident.updated`, `incident.resolved`, `notification.created`)

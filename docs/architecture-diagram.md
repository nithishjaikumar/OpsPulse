# OpsPulse Architecture Diagrams

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Edge["Simulated Edge Fleet (Python asyncio)"]
        D1["Device Simulator<br/>(Temp / Heartbeat / Battery / Faults)"]
        BUF["SQLite Offline Buffer<br/>(Persistent WAL)"]
        D1 -->|"Online"| HTTP["httpx Client<br/>(Backoff + Jitter)"]
        D1 -->|"Offline / 5xx / 429"| BUF
        BUF -->|"Reconnect Batch Replay"| HTTP
    end

    subgraph API["FastAPI Modular Monolith (Port 8000)"]
        ING["Ingestion API<br/>(/events, /events/batch)"]
        AUTH["Auth & Security<br/>(Argon2id, JWT, Device Key, Rate Limit)"]
        REST["Operator REST APIs<br/>(Devices, Rules, Incidents, Chaos, Health)"]
        SSE["SSE Stream Endpoint<br/>(/api/v1/stream)"]
    end

    subgraph DB["PostgreSQL 16 (Single Durable Store)"]
        EVT[("events<br/>UNIQUE(device_id, event_id)")]
        JOB[("event_jobs<br/>SKIP LOCKED Queue")]
        INC[("incidents<br/>Partial Unique Index")]
        OBX[("notification_outbox<br/>Atomic Outbox")]
        NOTIF[("notifications")]
        EVAL[("rule_evaluations")]
        BUS(("LISTEN / NOTIFY<br/>opspulse_realtime"))
    end

    subgraph Workers["Independent Worker Process"]
        EW["Event Worker<br/>(Lease Fencing + Retries + DLQ)"]
        IM["Inactivity Monitor<br/>(Periodic Liveness Scan)"]
        NW["Notification Worker<br/>(In-App / Mailpit SMTP / Retry)"]
    end

    UI["React 18 + TS Dashboard<br/>(TanStack Query + Recharts + Zustand)"]

    HTTP -->|"X-Device-Key"| AUTH --> ING
    ING -->|"Single Atomic Tx"| EVT
    ING -->|"Single Atomic Tx"| JOB
    ING -.->|"NOTIFY"| BUS

    JOB -->|"SELECT FOR UPDATE SKIP LOCKED"| EW
    EW -->|"Explainable Eval"| EVAL
    EW -->|"Create / Correlate"| INC
    EW -->|"Atomic Outbox Row"| OBX
    EW -.->|"NOTIFY"| BUS

    IM -->|"Offline Detection"| INC
    OBX --> NW --> NOTIF
    NW -.->|"NOTIFY"| BUS

    BUS -->|"Bounded Client Queues"| SSE
    SSE -->|"Live Updates"| UI
    UI -->|"REST + Cookie/Bearer"| AUTH --> REST
    REST <--> DB
```

## 2. Database Entity Relationship Diagram

```mermaid
erDiagram
    OPERATORS ||--o{ REFRESH_TOKENS : owns
    OPERATORS ||--o{ NOTIFICATIONS : receives
    OPERATORS ||--o{ INCIDENTS : acknowledges_resolves

    DEVICES ||--o{ EVENTS : emits
    DEVICES ||--o{ DEVICE_CONNECTION_HISTORY : transitions
    DEVICES ||--o{ INCIDENTS : triggers

    EVENTS ||--|| EVENT_JOBS : queued_as
    EVENTS ||--o{ RULE_EVALUATIONS : evaluated_by
    EVENTS ||--o{ INCIDENT_EVENTS : linked_to

    RULES ||--o{ INCIDENTS : produces
    RULES ||--o{ RULE_EVALUATIONS : generates

    INCIDENTS ||--o{ INCIDENT_EVENTS : aggregates
    INCIDENTS ||--o{ NOTIFICATION_OUTBOX : emits
    NOTIFICATION_OUTBOX ||--o| NOTIFICATIONS : delivers_to
```

## 3. Event Ingestion & Idempotency Sequence

```mermaid
sequenceDiagram
    participant Sim as Device Simulator
    participant API as FastAPI Ingestion
    participant PG as PostgreSQL
    participant W as Event Worker
    participant SSE as SSE Broker -> UI

    Sim->>API: POST /api/v1/events (X-Device-Key, event_id)
    API->>API: Validate schema, payload range & rate limit
    API->>PG: BEGIN; INSERT events ON CONFLICT (device_id, event_id) DO NOTHING
    alt Newly Inserted
        API->>PG: INSERT event_jobs (status='pending')
        API->>PG: Lock device row; update last_contact_at & latest_telemetry (if strictly newer)
        API->>PG: SELECT pg_notify('opspulse_realtime', event.accepted)
        API->>PG: COMMIT
        API-->>Sim: 202 Accepted (row_id, job_id)
        PG-->>SSE: Deliver NOTIFY after commit
    else Duplicate Conflict
        API->>PG: SELECT existing payload_hash
        alt Identical Hash
            API-->>Sim: 200 OK (status='duplicate')
        else Differing Hash
            API-->>Sim: 409 Conflict (EVENT_ID_CONFLICT)
        end
    end
    W->>PG: SELECT ... FROM event_jobs FOR UPDATE SKIP LOCKED
    W->>PG: Evaluate rules, correlate incident, insert notification_outbox
    W->>PG: UPDATE event_jobs SET status='completed' WHERE id=? AND lease_token=?
    W->>PG: COMMIT
```

## 4. Device Disconnection & Offline Replay Sequence

```mermaid
sequenceDiagram
    participant Dev as Simulated Device
    participant Buf as SQLite Buffer (WAL)
    participant API as FastAPI
    participant IM as Inactivity Monitor

    Dev->>Dev: Network Disconnect
    loop While Offline
        Dev->>Buf: Persist event (stable event_id, original occurred_at)
    end
    IM->>API: No contact >= threshold -> mark device offline & raise inactivity incident
    Dev->>Dev: Reconnect
    Dev->>Buf: Peek batch (marks is_buffered_replay=true)
    Dev->>API: POST /api/v1/events/batch
    API-->>Dev: Per-event results (accepted / duplicate / rejected)
    Dev->>Buf: Delete ONLY accepted & duplicate event_ids
    Note over API: Historical readings flagged is_delayed=true<br/>and never overwrite newer telemetry
```

## 5. Worker Crash Recovery & Lease Fencing

```mermaid
sequenceDiagram
    participant WA as Worker A (Crashes)
    participant PG as PostgreSQL event_jobs
    participant WB as Worker B (Healthy)

    WA->>PG: Claim job (worker='A', lease_token=1, lease_expires_at=+30s)
    WA--xWA: Process crash / network hang
    Note over PG: 30s passes; lease expires
    WB->>PG: SELECT ... WHERE status='processing' AND lease_expires_at < NOW() FOR UPDATE SKIP LOCKED
    WB->>PG: Update (worker='B', lease_token=2, lease_expires_at=+30s)
    opt Stale Worker A wakes up
        WA->>PG: UPDATE ... WHERE id=? AND worker='A' AND lease_token=1
        PG-->>WA: 0 rows updated (FENCED!) -> WA rolls back side effects
    end
    WB->>PG: Commit effects + status='completed' WHERE lease_token=2
```

## 6. Incident Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> Open: Rule matched (active unique index)
    Open --> Open: Repeated match (occurrence_count + 1)
    Open --> Acknowledged: Operator acknowledges
    Acknowledged --> Acknowledged: Repeated match (occurrence_count + 1)
    Open --> Resolved: Operator resolves (with notes)
    Acknowledged --> Resolved: Operator resolves (with notes)
    Resolved --> [*]: Archived (immutable history)
```

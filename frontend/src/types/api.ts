export interface Paginated<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface Operator {
  id: string
  workspace_id?: string
  email: string
  username: string
  full_name: string
  role: 'admin' | 'operator' | 'viewer' | 'demo' | 'admin_demo'
  is_active: boolean
  notification_preferences: {
    in_app: boolean
    smtp: boolean
    min_severity: 'info' | 'warning' | 'critical'
  }
  created_at: string
  last_login_at: string | null
  workspace_expires_at?: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_at: string
  operator: Operator
}

export interface Device {
  id: string
  device_id: string
  name: string
  device_type: string
  location: string
  api_key_prefix: string
  connection_status: 'online' | 'offline' | 'unknown'
  is_enabled: boolean
  registered_at: string
  last_contact_at: string | null
  last_heartbeat_at: string | null
  last_event_occurred_at: string | null
  last_event_seq: number | null
  last_event_id: string | null
  latest_telemetry: Record<string, any>
  metadata_json: Record<string, any>
  last_status_change_at: string
  active_incident_count: number
  highest_active_severity: 'info' | 'warning' | 'critical' | null
}

export interface DeviceConnectionHistory {
  id: string
  device_id: string
  previous_status: string
  new_status: string
  reason: string
  changed_at: string
}

export interface OpsEvent {
  id: string
  event_id: string
  device_id: string
  event_type: string
  occurred_at: string
  received_at: string
  processed_at: string | null
  schema_version: string
  payload: Record<string, any>
  device_seq: number | null
  is_delayed: boolean
  is_buffered_replay: boolean
  simulation_meta: Record<string, any> | null
  correlation_id: string
  processing_status: 'pending' | 'processed' | 'failed' | 'dead_letter'
}

export interface JourneyStage {
  stage: string
  status: 'completed' | 'skipped' | 'pending' | 'failed' | 'not_recorded'
  timestamp: string | null
  duration_ms: number | null
  detail: string
}

export interface RuleEvaluation {
  id: string
  rule_id: string
  rule_version: number
  rule_name: string | null
  event_row_id: string | null
  device_id: string
  event_id: string | null
  correlation_id: string
  field_name: string | null
  actual_value: any
  expected_condition: string
  matched: boolean
  is_historical: boolean
  reason: string
  action_taken: string
  incident_id: string | null
  evaluated_at: string
}

export interface EventJourney {
  event: OpsEvent
  job_status: string | null
  job_attempts: number | null
  job_worker_id: string | null
  job_last_error: string | null
  stages: JourneyStage[]
  evaluations: RuleEvaluation[]
  linked_incident_ids: string[]
}

export interface Rule {
  id: string
  name: string
  description: string
  category: 'threshold' | 'inactivity' | 'event_type'
  version: number
  event_type: string | null
  field_path: string | null
  operator: 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'ne' | null
  threshold_value: number | null
  inactivity_seconds: number | null
  severity: 'info' | 'warning' | 'critical'
  device_scope: string | null
  location_scope: string | null
  is_enabled: boolean
  notify_on_trigger: boolean
  notify_operator_ids: string[]
  created_at: string
  updated_at: string
}

export interface RuleDryRunResult {
  matched: boolean
  in_scope: boolean
  field_name: string | null
  actual_value: any
  expected_condition: string
  reason: string
  expected_action: string
  severity: string
  is_historical: boolean
  validation_errors: string[]
}

export interface Incident {
  id: string
  device_id: string
  device_name: string | null
  device_location: string | null
  rule_id: string
  rule_name: string | null
  rule_version: number
  rule_snapshot: Record<string, any>
  title: string
  description: string
  severity: 'info' | 'warning' | 'critical'
  status: 'open' | 'acknowledged' | 'resolved'
  is_historical: boolean
  first_occurred_at: string
  last_occurred_at: string
  created_at: string
  acknowledged_at: string | null
  resolved_at: string | null
  acknowledged_by_id: string | null
  acknowledged_by_name: string | null
  resolved_by_id: string | null
  resolved_by_name: string | null
  occurrence_count: number
  resolution_notes: string | null
  last_event_id: string | null
}

export interface ActivityLog {
  id: string
  actor_type: string
  actor_id: string | null
  actor_name: string
  action: string
  resource_type: string
  resource_id: string | null
  details: Record<string, any>
  correlation_id: string | null
  created_at: string
}

export interface NotificationItem {
  id: string
  outbox_id: string | null
  incident_id: string | null
  recipient_operator_id: string
  title: string
  message: string
  severity: 'info' | 'warning' | 'critical'
  delivery_status: string
  is_read: boolean
  read_at: string | null
  created_at: string
}

export interface NotificationOutboxItem {
  id: string
  incident_id: string | null
  recipient_operator_id: string | null
  destination: string
  channel: string
  title: string
  message: string
  severity: string
  status: 'pending' | 'processing' | 'delivered' | 'retry_scheduled' | 'dead_letter'
  attempt_count: number
  max_attempts: number
  next_retry_at: string
  last_error: string | null
  created_at: string
  delivered_at: string | null
}

export interface EventJob {
  id: string
  event_row_id: string
  device_id: string
  event_id: string
  status: 'pending' | 'processing' | 'retry_scheduled' | 'completed' | 'dead_letter'
  attempt_count: number
  max_attempts: number
  created_at: string
  next_retry_at: string
  processing_started_at: string | null
  lease_expires_at: string | null
  worker_id: string | null
  lease_token: number
  last_error: string | null
  error_class: string | null
  completed_at: string | null
}

export interface WorkerHeartbeat {
  worker_id: string
  worker_type: string
  status: string
  started_at: string
  last_heartbeat_at: string
  jobs_processed: number
  jobs_failed: number
  age_seconds: number
  metadata_json: Record<string, any>
}

export interface SystemHealth {
  status: 'healthy' | 'degraded' | 'unhealthy'
  timestamp: string
  demo_mode: boolean
  database: { status: string; error: string | null }
  workers: WorkerHeartbeat[]
  active_event_workers: number
  queue_depth: number
  dead_letter_jobs: number
  notification_failures: number
  notification_delivery_mode: 'in_app_only' | 'smtp' | 'simulate_failure'
  connected_sse_clients: number
}

export interface SystemMetrics {
  timestamp: string
  devices: {
    total: number
    online: number
    offline: number
    unknown: number
    fleet_health_pct: number
  }
  events: {
    total_received: number
    total_processed: number
    total_delayed: number
    received_rate_per_min_5m: number
    processed_rate_per_min_5m: number
  }
  incidents: {
    active: number
    critical_active: number
    mtta_seconds: number | null
    mttr_seconds: number | null
  }
  queue: {
    depth: number
    oldest_pending_age_seconds: number
    retry_scheduled: number
    dead_letter: number
  }
  notifications: { failures: number }
  workers: { active_count: number; max_heartbeat_age_seconds: number }
  throughput_series: Array<{
    ts: string
    received: number
    processed: number
    delayed: number
  }>
  process: {
    uptime_seconds: number
    process_accepted_events: number
    process_duplicate_events: number
    process_conflict_events: number
    process_rejected_events: number
    ingestion_rate_per_sec_1m: number
    ingest_latency_p50_ms: number
    ingest_latency_p95_ms: number
    api_latency_p50_ms: number
    api_latency_p95_ms: number
    connected_sse_clients: number
    metrics_persistence_note: string
  }
}

export interface ChaosScenario {
  id: string
  name: string
  category: string
  description: string
  expected_behaviour: string
}

export interface ChaosScenarioResult {
  scenario_id: string
  scenario_name: string
  status: 'passed' | 'failed' | 'incomplete'
  started_at: string
  finished_at: string
  duration_ms: number
  expected_behaviour: string
  observed_behaviour: string
  metrics: Record<string, any>
  event_ids: string[]
  incident_ids: string[]
  logs: string[]
}

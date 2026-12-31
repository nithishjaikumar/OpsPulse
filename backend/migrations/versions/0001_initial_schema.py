"""Initial OpsPulse schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operators",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="operator"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "notification_preferences",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{\"in_app\": true, \"smtp\": false, \"min_severity\": \"info\"}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('admin', 'operator', 'viewer')", name="ck_operators_role"),
    )
    op.create_index("ix_operators_email", "operators", ["email"], unique=True)
    op.create_index("ix_operators_username", "operators", ["username"], unique=True)

    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "operator_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operators.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_refresh_tokens_operator_id", "refresh_tokens", ["operator_id"])
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)

    op.create_table(
        "devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("device_id", sa.String(80), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("device_type", sa.String(64), nullable=False, server_default="thermal_sensor"),
        sa.Column("location", sa.String(120), nullable=False),
        sa.Column("api_key_hash", sa.String(64), nullable=False),
        sa.Column("api_key_prefix", sa.String(16), nullable=False),
        sa.Column("connection_status", sa.String(24), nullable=False, server_default="unknown"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_seq", sa.BigInteger(), nullable=True),
        sa.Column("last_event_id", sa.String(128), nullable=True),
        sa.Column("latest_telemetry", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_status_change_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "connection_status IN ('online', 'offline', 'unknown')", name="ck_devices_connection_status"
        ),
    )
    op.create_index("ix_devices_device_id", "devices", ["device_id"], unique=True)
    op.create_index("ix_devices_location", "devices", ["location"])
    op.create_index("ix_devices_connection_status", "devices", ["connection_status"])
    op.create_index("ix_devices_location_status", "devices", ["location", "connection_status"])

    op.create_table(
        "device_connection_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "device_id",
            sa.String(80),
            sa.ForeignKey("devices.device_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("previous_status", sa.String(24), nullable=False),
        sa.Column("new_status", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_conn_hist_device_time", "device_connection_history", ["device_id", sa.text("changed_at DESC")]
    )

    op.create_table(
        "events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column(
            "device_id",
            sa.String(80),
            sa.ForeignKey("devices.device_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("schema_version", sa.String(16), nullable=False, server_default="1.0"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("device_seq", sa.BigInteger(), nullable=True),
        sa.Column("is_delayed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_buffered_replay", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("simulation_meta", postgresql.JSONB(), nullable=True),
        sa.Column("correlation_id", sa.String(64), nullable=False),
        sa.Column("processing_status", sa.String(24), nullable=False, server_default="pending"),
        sa.UniqueConstraint("device_id", "event_id", name="uq_events_device_event_id"),
        sa.CheckConstraint(
            "processing_status IN ('pending', 'processed', 'failed', 'dead_letter')",
            name="ck_events_processing_status",
        ),
    )
    op.create_index("ix_events_correlation_id", "events", ["correlation_id"])
    op.create_index("ix_events_device_occurred", "events", ["device_id", sa.text("occurred_at DESC")])
    op.create_index("ix_events_type_occurred", "events", ["event_type", sa.text("occurred_at DESC")])
    op.create_index("ix_events_received_desc", "events", [sa.text("received_at DESC")])
    op.create_index("ix_events_processing_status", "events", ["processing_status"])

    op.create_table(
        "event_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "event_row_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("device_id", sa.String(80), nullable=False),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(80), nullable=True),
        sa.Column("lease_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("error_class", sa.String(24), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'retry_scheduled', 'completed', 'dead_letter')",
            name="ck_event_jobs_status",
        ),
    )
    op.create_index(
        "ix_event_jobs_claimable",
        "event_jobs",
        ["status", "next_retry_at", "created_at"],
        postgresql_where=sa.text("status IN ('pending', 'retry_scheduled')"),
    )
    op.create_index(
        "ix_event_jobs_expired_lease",
        "event_jobs",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'processing'"),
    )

    op.create_table(
        "rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("event_type", sa.String(64), nullable=True),
        sa.Column("field_path", sa.String(120), nullable=True),
        sa.Column("operator", sa.String(16), nullable=True),
        sa.Column("threshold_value", sa.Float(), nullable=True),
        sa.Column("inactivity_seconds", sa.Integer(), nullable=True),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
        sa.Column("device_scope", sa.String(80), nullable=True),
        sa.Column("location_scope", sa.String(120), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notify_on_trigger", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "notify_operator_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("category IN ('threshold', 'inactivity', 'event_type')", name="ck_rules_category"),
        sa.CheckConstraint("severity IN ('info', 'warning', 'critical')", name="ck_rules_severity"),
        sa.CheckConstraint(
            "operator IS NULL OR operator IN ('gt', 'gte', 'lt', 'lte', 'eq', 'ne')",
            name="ck_rules_operator",
        ),
        sa.CheckConstraint(
            "inactivity_seconds IS NULL OR inactivity_seconds >= 5",
            name="ck_rules_inactivity_min",
        ),
    )
    op.create_index("ix_rules_enabled_category", "rules", ["is_enabled", "category"])

    op.create_table(
        "incidents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "device_id",
            sa.String(80),
            sa.ForeignKey("devices.device_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("rule_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("is_historical", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "acknowledged_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operators.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "resolved_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operators.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("last_event_id", sa.String(128), nullable=True),
        sa.CheckConstraint("severity IN ('info', 'warning', 'critical')", name="ck_incidents_severity"),
        sa.CheckConstraint("status IN ('open', 'acknowledged', 'resolved')", name="ck_incidents_status"),
        sa.CheckConstraint("occurrence_count >= 1", name="ck_incidents_occurrence_positive"),
    )
    op.create_index(
        "uq_active_incident_device_rule",
        "incidents",
        ["device_id", "rule_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'acknowledged') AND is_historical = FALSE"),
    )
    op.create_index(
        "ix_incidents_status_severity", "incidents", ["status", "severity", sa.text("last_occurred_at DESC")]
    )
    op.create_index("ix_incidents_device_status", "incidents", ["device_id", "status"])

    op.create_table(
        "incident_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "event_row_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_id", sa.String(80), nullable=False),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("incident_id", "event_row_id", name="uq_incident_event_link"),
    )
    op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"])
    op.create_index("ix_incident_events_event_row_id", "incident_events", ["event_row_id"])

    op.create_table(
        "rule_evaluations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "event_row_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("device_id", sa.String(80), nullable=False),
        sa.Column("event_id", sa.String(128), nullable=True),
        sa.Column("correlation_id", sa.String(64), nullable=False),
        sa.Column("field_name", sa.String(120), nullable=True),
        sa.Column("actual_value", postgresql.JSONB(), nullable=True),
        sa.Column("expected_condition", sa.String(255), nullable=False),
        sa.Column("matched", sa.Boolean(), nullable=False),
        sa.Column("is_historical", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("action_taken", sa.String(48), nullable=False),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rule_evaluations_rule_id", "rule_evaluations", ["rule_id"])
    op.create_index("ix_rule_evaluations_event_row_id", "rule_evaluations", ["event_row_id"])
    op.create_index("ix_rule_evaluations_correlation_id", "rule_evaluations", ["correlation_id"])
    op.create_index("ix_rule_eval_device_time", "rule_evaluations", ["device_id", sa.text("evaluated_at DESC")])

    op.create_table(
        "notification_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "recipient_operator_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operators.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("destination", sa.String(255), nullable=False),
        sa.Column("channel", sa.String(24), nullable=False, server_default="in_app"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(80), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'delivered', 'retry_scheduled', 'dead_letter')",
            name="ck_outbox_status",
        ),
        sa.CheckConstraint("channel IN ('in_app', 'smtp')", name="ck_outbox_channel"),
    )
    op.create_index("ix_notification_outbox_incident_id", "notification_outbox", ["incident_id"])
    op.create_index(
        "ix_outbox_pending_retry",
        "notification_outbox",
        ["status", "next_retry_at"],
        postgresql_where=sa.text("status IN ('pending', 'retry_scheduled')"),
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "outbox_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("notification_outbox.id", ondelete="SET NULL"),
            unique=True,
            nullable=True,
        ),
        sa.Column(
            "incident_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "recipient_operator_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operators.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
        sa.Column("delivery_status", sa.String(24), nullable=False, server_default="delivered"),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_notifications_operator_unread",
        "notifications",
        ["recipient_operator_id", "is_read", sa.text("created_at DESC")],
    )

    op.create_table(
        "activity_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("actor_type", sa.String(24), nullable=False),
        sa.Column("actor_id", sa.String(120), nullable=True),
        sa.Column("actor_name", sa.String(120), nullable=False, server_default="system"),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", sa.String(120), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("correlation_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_activity_log_action", "activity_log", ["action"])
    op.create_index(
        "ix_activity_resource", "activity_log", ["resource_type", "resource_id", sa.text("created_at DESC")]
    )
    op.create_index("ix_activity_created_desc", "activity_log", [sa.text("created_at DESC")])

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(80), primary_key=True),
        sa.Column("worker_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("jobs_processed", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("jobs_failed", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_table("worker_heartbeats")
    op.drop_table("activity_log")
    op.drop_table("notifications")
    op.drop_table("notification_outbox")
    op.drop_table("rule_evaluations")
    op.drop_table("incident_events")
    op.drop_table("incidents")
    op.drop_table("rules")
    op.drop_table("event_jobs")
    op.drop_table("events")
    op.drop_table("device_connection_history")
    op.drop_table("devices")
    op.drop_table("refresh_tokens")
    op.drop_table("operators")

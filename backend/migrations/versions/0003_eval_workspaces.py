"""Add server-side evaluation_workspaces and workspace_id multi-tenant isolation.

Revision ID: 0003_eval_workspaces
Revises: 0002_auth_intelligence_search
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_eval_workspaces"
down_revision: str | None = "0002_auth_intelligence_search"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCOPED_TABLES = [
    "operators",
    "devices",
    "device_connection_history",
    "events",
    "event_jobs",
    "rules",
    "incidents",
    "incident_correlations",
    "incident_events",
    "rule_evaluations",
    "notification_outbox",
    "notifications",
    "activity_log",
]


def _drop_fk_on_column(table: str, column: str) -> None:
    op.execute(
        f"""
        DO $$
        DECLARE r RECORD;
        BEGIN
            FOR r IN
                SELECT tc.constraint_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.table_name = '{table}'
                  AND tc.constraint_type = 'FOREIGN KEY'
                  AND kcu.column_name = '{column}'
            LOOP
                EXECUTE format('ALTER TABLE {table} DROP CONSTRAINT %I', r.constraint_name);
            END LOOP;
        END $$;
        """
    )


def _drop_unique_on_column(table: str, column: str) -> None:
    op.execute(
        f"""
        DO $$
        DECLARE r RECORD;
        BEGIN
            FOR r IN
                SELECT tc.constraint_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name
                 AND tc.table_schema = kcu.table_schema
                WHERE tc.table_name = '{table}'
                  AND tc.constraint_type = 'UNIQUE'
                  AND kcu.column_name = '{column}'
                  AND (
                      SELECT count(*) FROM information_schema.key_column_usage k2
                      WHERE k2.constraint_name = tc.constraint_name
                        AND k2.table_schema = tc.table_schema
                  ) = 1
            LOOP
                EXECUTE format('ALTER TABLE {table} DROP CONSTRAINT %I', r.constraint_name);
            END LOOP;
        END $$;
        """
    )


def upgrade() -> None:
    # 1. Create evaluation_workspaces table for bounded Admin Demo lifecycle management
    op.create_table(
        "evaluation_workspaces",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reset_count", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("status IN ('active', 'expired')", name="ck_eval_ws_status"),
    )
    op.create_index("ix_eval_ws_expires", "evaluation_workspaces", ["status", "expires_at"])

    # 2. Extend operator role & auth_provider checks to include 'admin_demo' (NEVER elevates to 'admin')
    op.drop_constraint("ck_operators_role", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_role",
        "operators",
        "role IN ('admin', 'operator', 'viewer', 'demo', 'admin_demo')",
    )
    op.drop_constraint("ck_operators_auth_provider", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_auth_provider",
        "operators",
        "auth_provider IN ('local', 'google', 'demo', 'admin_demo')",
    )

    # 3. Add workspace_id column (default 'default' preserves all existing owner data & queries)
    for tbl in SCOPED_TABLES:
        op.add_column(
            tbl,
            sa.Column("workspace_id", sa.String(64), nullable=False, server_default="default"),
        )
        op.create_index(f"ix_{tbl}_workspace_id", tbl, ["workspace_id"])

    # 4. Convert device_id uniqueness & FKs to composite (workspace_id, device_id)
    _drop_fk_on_column("device_connection_history", "device_id")
    _drop_fk_on_column("events", "device_id")
    _drop_fk_on_column("incidents", "device_id")

    op.drop_index("ix_devices_device_id", table_name="devices")
    _drop_unique_on_column("devices", "device_id")
    op.create_unique_constraint("uq_devices_workspace_device_id", "devices", ["workspace_id", "device_id"])
    op.create_index("ix_devices_device_id", "devices", ["device_id"])

    op.create_foreign_key(
        "fk_conn_hist_ws_device",
        "device_connection_history",
        "devices",
        ["workspace_id", "device_id"],
        ["workspace_id", "device_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_events_ws_device",
        "events",
        "devices",
        ["workspace_id", "device_id"],
        ["workspace_id", "device_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_incidents_ws_device",
        "incidents",
        "devices",
        ["workspace_id", "device_id"],
        ["workspace_id", "device_id"],
        ondelete="CASCADE",
    )

    # 5. Scope event idempotency, rule names, and active incident deduplication by workspace_id
    op.drop_constraint("uq_events_device_event_id", "events", type_="unique")
    op.create_unique_constraint(
        "uq_events_ws_device_event_id", "events", ["workspace_id", "device_id", "event_id"]
    )

    _drop_unique_on_column("rules", "name")
    op.create_unique_constraint("uq_rules_workspace_name", "rules", ["workspace_id", "name"])

    op.drop_index("uq_active_incident_device_rule", table_name="incidents")
    op.create_index(
        "uq_active_incident_device_rule",
        "incidents",
        ["workspace_id", "device_id", "rule_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'acknowledged') AND is_historical = FALSE"),
    )

    # Helpful composite indexes for fast workspace-scoped reads
    op.create_index("ix_events_ws_received_desc", "events", ["workspace_id", sa.text("received_at DESC")])
    op.create_index(
        "ix_incidents_ws_status_sev",
        "incidents",
        ["workspace_id", "status", "severity", sa.text("last_occurred_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_incidents_ws_status_sev", table_name="incidents")
    op.drop_index("ix_events_ws_received_desc", table_name="events")

    # Purge non-default workspaces before restoring global unique constraints
    for tbl in reversed(SCOPED_TABLES):
        op.execute(f"DELETE FROM {tbl} WHERE workspace_id <> 'default'")

    op.drop_index("uq_active_incident_device_rule", table_name="incidents")
    op.create_index(
        "uq_active_incident_device_rule",
        "incidents",
        ["device_id", "rule_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'acknowledged') AND is_historical = FALSE"),
    )

    op.drop_constraint("uq_rules_workspace_name", "rules", type_="unique")
    op.create_unique_constraint("rules_name_key", "rules", ["name"])

    op.drop_constraint("uq_events_ws_device_event_id", "events", type_="unique")
    op.create_unique_constraint("uq_events_device_event_id", "events", ["device_id", "event_id"])

    op.drop_constraint("fk_incidents_ws_device", "incidents", type_="foreignkey")
    op.drop_constraint("fk_events_ws_device", "events", type_="foreignkey")
    op.drop_constraint("fk_conn_hist_ws_device", "device_connection_history", type_="foreignkey")

    op.drop_index("ix_devices_device_id", table_name="devices")
    op.drop_constraint("uq_devices_workspace_device_id", "devices", type_="unique")
    op.create_unique_constraint("devices_device_id_key", "devices", ["device_id"])
    op.create_index("ix_devices_device_id", "devices", ["device_id"], unique=True)

    op.create_foreign_key(
        "device_connection_history_device_id_fkey",
        "device_connection_history",
        "devices",
        ["device_id"],
        ["device_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "events_device_id_fkey",
        "events",
        "devices",
        ["device_id"],
        ["device_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "incidents_device_id_fkey",
        "incidents",
        "devices",
        ["device_id"],
        ["device_id"],
        ondelete="CASCADE",
    )

    for tbl in SCOPED_TABLES:
        op.drop_index(f"ix_{tbl}_workspace_id", table_name=tbl)
        op.drop_column(tbl, "workspace_id")

    op.drop_constraint("ck_operators_auth_provider", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_auth_provider", "operators", "auth_provider IN ('local', 'google', 'demo')"
    )
    op.drop_constraint("ck_operators_role", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_role", "operators", "role IN ('admin', 'operator', 'viewer', 'demo')"
    )
    op.drop_index("ix_eval_ws_expires", table_name="evaluation_workspaces")
    op.drop_table("evaluation_workspaces")

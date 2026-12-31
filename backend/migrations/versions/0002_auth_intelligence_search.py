"""Add Google OAuth/RBAC/demo roles, gateway_id, incident_correlations, and pg_trgm search.

Revision ID: 0002_auth_intelligence_search
Revises: 0001_initial_schema
Create Date: 2027-01-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_auth_intelligence_search"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Operators: extend role constraint to include 'demo', add Google OIDC fields
    op.drop_constraint("ck_operators_role", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_role", "operators", "role IN ('admin', 'operator', 'viewer', 'demo')"
    )
    op.add_column(
        "operators",
        sa.Column("auth_provider", sa.String(24), nullable=False, server_default="local"),
    )
    op.add_column("operators", sa.Column("google_sub", sa.String(128), nullable=True))
    op.add_column(
        "operators",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("operators", sa.Column("avatar_url", sa.String(512), nullable=True))
    op.create_index("ix_operators_google_sub", "operators", ["google_sub"], unique=True)
    op.create_check_constraint(
        "ck_operators_auth_provider", "operators", "auth_provider IN ('local', 'google', 'demo')"
    )

    # 2. Short-lived OAuth PKCE/state/nonce storage (no Redis required)
    op.create_table(
        "oauth_states",
        sa.Column("state", sa.String(128), primary_key=True),
        sa.Column("code_verifier", sa.String(256), nullable=False),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("redirect_uri", sa.String(512), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 3. Devices: optional shared gateway_id for infrastructure correlation
    op.add_column("devices", sa.Column("gateway_id", sa.String(80), nullable=True))
    op.create_index("ix_devices_gateway_id", "devices", ["gateway_id"])

    # 4. Intelligent incident correlation parent groups
    op.create_table(
        "incident_correlations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("title", sa.String(220), nullable=False),
        sa.Column("location", sa.String(120), nullable=True),
        sa.Column("gateway_id", sa.String(80), nullable=True),
        sa.Column("category", sa.String(48), nullable=False, server_default="shared_infrastructure"),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("confidence_score", sa.Float(), nullable=False, server_default="0.7"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("child_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('active', 'resolved')", name="ck_inc_corr_status"),
    )
    op.create_index("ix_incident_correlations_location", "incident_correlations", ["location"])
    op.create_index("ix_incident_correlations_gateway_id", "incident_correlations", ["gateway_id"])

    op.add_column(
        "incidents",
        sa.Column(
            "correlation_group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("incident_correlations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_incidents_correlation_group_id", "incidents", ["correlation_group_id"])

    # 5. PostgreSQL pg_trgm extension + trigram indexes for fuzzy universal search
    # Guarded gracefully so restricted cloud DBs still migrate cleanly.
    op.execute(
        """
        DO $$
        BEGIN
            CREATE EXTENSION IF NOT EXISTS pg_trgm;
            CREATE INDEX IF NOT EXISTS ix_devices_name_trgm ON devices USING gin (name gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_devices_location_trgm ON devices USING gin (location gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_incidents_title_trgm ON incidents USING gin (title gin_trgm_ops);
            CREATE INDEX IF NOT EXISTS ix_rules_name_trgm ON rules USING gin (name gin_trgm_ops);
        EXCEPTION WHEN insufficient_privilege OR feature_not_supported THEN
            RAISE NOTICE 'pg_trgm extension unavailable; falling back to ILIKE search.';
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_incidents_correlation_group_id", table_name="incidents")
    op.drop_column("incidents", "correlation_group_id")
    op.drop_table("incident_correlations")
    op.drop_index("ix_devices_gateway_id", table_name="devices")
    op.drop_column("devices", "gateway_id")
    op.drop_table("oauth_states")
    op.drop_constraint("ck_operators_auth_provider", "operators", type_="check")
    op.drop_index("ix_operators_google_sub", table_name="operators")
    op.drop_column("operators", "avatar_url")
    op.drop_column("operators", "email_verified")
    op.drop_column("operators", "google_sub")
    op.drop_column("operators", "auth_provider")
    op.drop_constraint("ck_operators_role", "operators", type_="check")
    op.create_check_constraint(
        "ck_operators_role", "operators", "role IN ('admin', 'operator', 'viewer')"
    )

"""Initial schema — all tables, enums, indexes, and audit trigger.

Revision ID: 0001
Create Date: 2026-05-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Enable pgcrypto for gen_random_uuid() ─────────────────────────────────
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # ── Enums ──────────────────────────────────────────────────────────────────
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE user_role AS ENUM
                ('patient','clinician','admin','employer','super_admin');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE assessment_category AS ENUM
                ('ptsd','anxiety','depression','debriefing','custom');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE severity_band AS ENUM
                ('normal','mild','moderate','severe','extreme');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE response_type AS ENUM
                ('likert','yes_no','free_text','multi_select');
        EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """)

    # ── users ─────────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("role", sa.Enum("patient","clinician","admin","employer","super_admin", name="user_role"), nullable=False),
        sa.Column("email_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("email_enc", sa.Text, nullable=False),
        sa.Column("full_name_enc", sa.Text, nullable=False),
        sa.Column("national_id_enc", sa.Text, nullable=True),
        sa.Column("contact_enc", sa.Text, nullable=True),
        sa.Column("unit", sa.String(128), nullable=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("last_login", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_users_email_hash", "users", ["email_hash"])
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_unit", "users", ["unit"])

    # ── patient_records ───────────────────────────────────────────────────────
    op.create_table(
        "patient_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False),
        sa.Column("date_of_birth_enc", sa.Text, nullable=True),
        sa.Column("gender_enc", sa.Text, nullable=True),
        sa.Column("service_branch", sa.String(64), nullable=True),
        sa.Column("rank", sa.String(64), nullable=True),
        sa.Column("years_of_service", sa.Integer, nullable=True),
        sa.Column("medical_history_enc", sa.Text, nullable=True),
        sa.Column("emergency_contact_enc", sa.Text, nullable=True),
        sa.Column("clinician_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_patient_records_user_id", "patient_records", ["user_id"])
    op.create_index("ix_patient_records_service_branch", "patient_records", ["service_branch"])

    # ── assessments ───────────────────────────────────────────────────────────
    op.create_table(
        "assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("code", sa.String(32), unique=True, nullable=False),
        sa.Column("category", sa.Enum("ptsd","anxiety","depression","debriefing","custom", name="assessment_category"), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("version", sa.String(16), nullable=False, server_default="1.0"),
        sa.Column("instructions", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ── questions ─────────────────────────────────────────────────────────────
    op.create_table(
        "questions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("assessment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_index", sa.Integer, nullable=False, server_default="0"),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("subscale", sa.String(64), nullable=True),
        sa.Column("response_type", sa.Enum("likert","yes_no","free_text","multi_select", name="response_type"), nullable=False, server_default="likert"),
        sa.Column("options", postgresql.JSONB, nullable=True),
        sa.Column("weight", sa.Integer, nullable=False, server_default="1"),
        sa.Column("is_required", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ── scoring_rules ─────────────────────────────────────────────────────────
    op.create_table(
        "scoring_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("assessment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("min_score", sa.Integer, nullable=False),
        sa.Column("max_score", sa.Integer, nullable=False),
        sa.Column("severity_band", sa.Enum("normal","mild","moderate","severe","extreme", name="severity_band"), nullable=False),
        sa.Column("fit_for_duty", sa.Boolean, nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ── assessment_results ────────────────────────────────────────────────────
    op.create_table(
        "assessment_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("patient_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patient_records.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("administered_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("raw_responses_enc", sa.Text, nullable=False),
        sa.Column("scores_enc", sa.Text, nullable=False),
        sa.Column("total_score", sa.Integer, nullable=False),
        sa.Column("severity_band", sa.Enum("normal","mild","moderate","severe","extreme", name="severity_band"), nullable=False),
        sa.Column("fit_for_duty", sa.Boolean, nullable=False),
        sa.Column("notes_enc", sa.Text, nullable=True),
        sa.Column("incident_date", sa.Date, nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_assessment_results_patient_record_id", "assessment_results", ["patient_record_id"])
    op.create_index("ix_assessment_results_severity_band", "assessment_results", ["severity_band"])
    op.create_index("ix_assessment_results_fit_for_duty", "assessment_results", ["fit_for_duty"])
    op.create_index("ix_assessment_results_completed_at", "assessment_results", ["completed_at"])

    # ── consent_tokens ────────────────────────────────────────────────────────
    op.create_table(
        "consent_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requester_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope", sa.String(256), nullable=False),
        sa.Column("jti", sa.String(64), unique=True, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_uses", sa.Integer, nullable=False, server_default="1"),
        sa.Column("use_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_revoked", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("purpose", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_consent_tokens_patient_id", "consent_tokens", ["patient_id"])
    op.create_index("ix_consent_tokens_jti", "consent_tokens", ["jti"])

    # ── audit_logs ────────────────────────────────────────────────────────────
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(64), nullable=True),
        sa.Column("ip_address", postgresql.INET, nullable=True),
        sa.Column("user_agent", sa.Text, nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("metadata", postgresql.JSONB, nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signature", sa.Text, nullable=False),
    )
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_occurred_at", "audit_logs", ["occurred_at"])

    # ── Append-only trigger for audit_logs (tamper protection) ────────────────
    op.execute("""
        CREATE OR REPLACE FUNCTION audit_logs_immutable()
        RETURNS TRIGGER LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs rows are immutable';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_audit_logs_no_update
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION audit_logs_immutable()
    """)

    # ── Row-level security: patients can only see their own records ───────────
    op.execute("ALTER TABLE patient_records ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE assessment_results ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE consent_tokens ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_immutable()")
    op.drop_table("audit_logs")
    op.drop_table("consent_tokens")
    op.drop_table("assessment_results")
    op.drop_table("scoring_rules")
    op.drop_table("questions")
    op.drop_table("assessments")
    op.drop_table("patient_records")
    op.drop_table("users")
    op.execute("DROP TYPE IF EXISTS severity_band")
    op.execute("DROP TYPE IF EXISTS response_type")
    op.execute("DROP TYPE IF EXISTS assessment_category")
    op.execute("DROP TYPE IF EXISTS user_role")

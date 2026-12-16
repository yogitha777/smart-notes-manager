"""enable_rls_and_revoke_supabase_api_privileges

Revision ID: 2a7f9c4e81b3
Revises: 1ff504ef7564
Create Date: 2026-12-16 17:45:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2a7f9c4e81b3"
down_revision: Union[str, None] = "1ff504ef7564"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_APP_TABLES = (
    "users",
    "password_reset_tokens",
    "subjects",
    "uploaded_files",
    "generated_pdfs",
    "shares",
    "rate_limit_buckets",
)


def upgrade() -> None:
    op.create_table(
        "rate_limit_buckets",
        sa.Column("bucket_key", sa.String(length=128), nullable=False),
        sa.Column("window_start_epoch", sa.BigInteger(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("expires_at_epoch", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("bucket_key"),
    )
    op.create_index(
        op.f("ix_rate_limit_buckets_expires_at_epoch"),
        "rate_limit_buckets",
        ["expires_at_epoch"],
        unique=False,
    )

    if op.get_bind().dialect.name == "postgresql":
        for table_name in _APP_TABLES:
            op.execute(f"ALTER TABLE public.{table_name} ENABLE ROW LEVEL SECURITY;")

        # Lock down Supabase Data API (PostgREST) roles without blocking the
        # backend's PostgreSQL owner/service connection (RLS is enabled without FORCE,
        # and no permissive policies are granted to anon or authenticated).
        op.execute(
            """
            DO $$
            DECLARE
                tbl TEXT;
                target_tables TEXT[] := ARRAY[
                    'users',
                    'password_reset_tokens',
                    'subjects',
                    'uploaded_files',
                    'generated_pdfs',
                    'shares',
                    'rate_limit_buckets'
                ];
            BEGIN
                IF to_regclass('public.alembic_version') IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY';
                END IF;

                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    FOREACH tbl IN ARRAY target_tables LOOP
                        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', tbl);
                    END LOOP;
                    IF to_regclass('public.alembic_version') IS NOT NULL THEN
                        EXECUTE 'REVOKE ALL ON TABLE public.alembic_version FROM anon';
                    END IF;
                    EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon';
                    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon';
                    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon';
                END IF;

                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    FOREACH tbl IN ARRAY target_tables LOOP
                        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM authenticated', tbl);
                    END LOOP;
                    IF to_regclass('public.alembic_version') IS NOT NULL THEN
                        EXECUTE 'REVOKE ALL ON TABLE public.alembic_version FROM authenticated';
                    END IF;
                    EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated';
                    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated';
                    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM authenticated';
                END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF to_regclass('public.alembic_version') IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE public.alembic_version DISABLE ROW LEVEL SECURITY';
                END IF;
            END
            $$;
            """
        )
        for table_name in reversed(_APP_TABLES):
            op.execute(f"ALTER TABLE public.{table_name} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        op.f("ix_rate_limit_buckets_expires_at_epoch"),
        table_name="rate_limit_buckets",
    )
    op.drop_table("rate_limit_buckets")

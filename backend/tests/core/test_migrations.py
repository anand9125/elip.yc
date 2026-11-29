"""The one migration: applies to an empty database, matches the models, rolls back cleanly."""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app.core import db_admin
from app.core.config import Settings
from app.models import Base

EXPECTED_TABLES = {
    # identity
    "users", "auth_identities", "sessions", "otp_codes",
    # L3: paid-action limits
    "usage_events",
    # people
    "profiles", "profile_experiences", "profile_education", "profile_skills", "resumes",
    "preferences", "employer_blocks",
    # jobs
    "companies", "job_sources", "jobs", "ingest_runs",
    # matching
    "match_runs", "matches", "match_history", "match_feedback", "tracked_applications",
    # agent
    "conversations", "messages", "memory_events",
    # delivery
    "digests", "notifications", "tailored_resumes", "applications", "digest_settings",
    # companies
    "organizations", "org_members", "org_invitations", "roles", "shortlists", "introductions", "hires",
    "hire_invoices", "invoice_sequences", "hire_ledger", "hire_refund_requests",
    "prior_contact_claims",
    "shortlist_feedback",  # P3-S2
    "role_applications", "job_public_pages",  # P3-S4
    "company_explanations", "company_conversations",  # P3-S6
    # quality
    "llm_calls", "llm_cache", "eval_runs", "eval_results", "audit_log",
}  # fmt: skip


@pytest.fixture
def scratch_db(settings: Settings) -> Iterator[str]:
    """An empty database just for migration tests, so they never disturb the others."""
    name = f"{settings.database_name}_migrations"
    db_admin.drop_database(name)
    db_admin.ensure_database(name)
    yield name
    db_admin.drop_database(name)


def _objects(settings: Settings, database: str) -> dict[str, set[str]]:
    with psycopg.connect(settings._dsn("postgresql", database)) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        }
        functions = {
            r[0]
            for r in conn.execute(
                "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public'"
            )
        }
        types = {
            r[0]
            for r in conn.execute(
                "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
                "WHERE n.nspname = 'public' AND t.typtype = 'e'"
            )
        }
        extensions = {r[0] for r in conn.execute("SELECT extname FROM pg_extension")}
        indexes = {
            r[0]
            for r in conn.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'")
        }
    return {"tables": tables, "functions": functions, "types": types,
            "extensions": extensions, "indexes": indexes}  # fmt: skip


def test_the_model_has_every_table_in_the_data_model() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_every_table_has_id_and_timestamps() -> None:
    for table in Base.metadata.tables.values():
        assert {"id", "created_at", "updated_at"} <= set(table.columns.keys()), table.name
        assert table.columns["id"].primary_key


def test_upgrade_then_downgrade_then_upgrade(settings: Settings, scratch_db: str) -> None:
    db_admin.upgrade(scratch_db)
    up = _objects(settings, scratch_db)
    assert up["tables"] >= EXPECTED_TABLES
    assert "procrastinate_jobs" in up["tables"]
    assert "vector" in up["extensions"]

    index_sql = "\n".join(up["indexes"])
    assert "USING hnsw (embedding vector_cosine_ops)" in index_sql
    assert index_sql.count("USING hnsw") == 2  # jobs and profiles
    assert "ix_jobs_search_vector_gin ON public.jobs USING gin (search_vector)" in index_sql
    assert "uq_matches_profile_id_job_id ON public.matches" in index_sql
    assert "uq_jobs_source_id_external_id ON public.jobs" in index_sql

    db_admin.downgrade(scratch_db)
    down = _objects(settings, scratch_db)
    assert down["tables"] == {"alembic_version"}
    assert down["functions"] == set()
    assert down["types"] == set()
    assert "vector" not in down["extensions"]

    db_admin.upgrade(scratch_db)
    assert _objects(settings, scratch_db)["tables"] == up["tables"]


def test_migration_matches_the_models(settings: Settings, scratch_db: str) -> None:
    """A model changed without a migration (or the reverse) fails here."""
    db_admin.upgrade(scratch_db)
    engine = create_engine(settings.database_url_for(scratch_db))
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(
                conn,
                opts={
                    "compare_type": True,
                    "include_object": lambda obj, name, type_, reflected, compare_to: (
                        not (name or "").startswith("procrastinate_")
                    ),
                },
            )
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()


def test_schema_rules_are_enforced(settings: Settings, scratch_db: str) -> None:
    db_admin.upgrade(scratch_db)
    with psycopg.connect(settings._dsn("postgresql", scratch_db), autocommit=True) as conn:
        cid = "00000000-0000-7000-8000-000000000001"
        conn.execute("INSERT INTO companies (id, name) VALUES (%s, 'Acme')", (cid,))
        insert_job = (
            "INSERT INTO jobs (id, company_id, title, description, content_hash, work_mode) "
            "VALUES (%s, %s, 'Senior Python Engineer', 'Build APIs with Postgres.', 'h', %s)"
        )
        conn.execute(insert_job, ("00000000-0000-7000-8000-000000000002", cid, "remote"))

        # Enumerated values are checked text.
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert_job, ("00000000-0000-7000-8000-000000000003", cid, "on_the_moon"))

        # The full-text column is generated from title, summary and description.
        hit = conn.execute(
            "SELECT count(*) FROM jobs WHERE search_vector @@ plainto_tsquery('english', 'python postgres')"
        ).fetchone()
        assert hit is not None and hit[0] == 1

        # Vectors must be 768-dimensional.
        with pytest.raises(psycopg.errors.DataException):
            conn.execute("UPDATE jobs SET embedding = '[1,2,3]'")

        # Emails are unique regardless of case.
        conn.execute(
            "INSERT INTO users (id, email) VALUES (%s, 'A@x.test')",
            ("00000000-0000-7000-8000-00000000000a",),
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO users (id, email) VALUES (%s, 'a@X.test')",
                ("00000000-0000-7000-8000-00000000000b",),
            )


def test_migrate_is_idempotent(settings: Settings, scratch_db: str) -> None:
    assert db_admin.migrate(scratch_db) is False  # the fixture already created it
    assert db_admin.migrate(scratch_db) is False
    assert _objects(settings, scratch_db)["tables"] >= EXPECTED_TABLES


def test_only_test_databases_can_be_dropped() -> None:
    with pytest.raises(ValueError, match="only test databases"):
        db_admin.drop_database("elip_dev")
    with pytest.raises(ValueError, match="unsafe database name"):
        db_admin.ensure_database('x"; DROP DATABASE postgres; --')

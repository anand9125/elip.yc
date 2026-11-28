"""Jobs tables: companies, sources, jobs and ingest runs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import (
    CompanySize,
    EmploymentType,
    JobOrigin,
    JobSourceKind,
    JobSourceStatus,
    RoleType,
    Seniority,
    WorkMode,
)
from app.core.db import Base, enum_check

EMBEDDING_DIM = 768

# Title weighs most, then the summary, then the description.
SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english', coalesce(title, '')), 'A') || "
    "setweight(to_tsvector('english', coalesce(summary, '')), 'B') || "
    "setweight(to_tsvector('english', left(coalesce(description, ''), 20000)), 'C')"
)

# Title and summary only: small enough to rank thousands of matches quickly.
SEARCH_HEAD_SQL = (
    "setweight(to_tsvector('english', coalesce(title, '')), 'A') || "
    "setweight(to_tsvector('english', coalesce(summary, '')), 'B')"
)


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        enum_check("size", CompanySize),
        Index("uq_companies_domain", "domain", unique=True),
        Index("ix_companies_name_lower", text("lower(name)")),
    )

    name: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))  # lower case, no scheme
    logo_url: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(String(64))  # contracts.Industry
    size: Mapped[str | None] = mapped_column(String(32))
    is_customer: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        enum_check("kind", JobSourceKind),
        enum_check("status", JobSourceStatus),
        Index("uq_job_sources_kind_board_token", "kind", "board_token", unique=True),
        Index("ix_job_sources_company_id", "company_id"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    board_token: Mapped[str | None] = mapped_column(String(255))  # NULL for hosted
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JobSourceStatus.ACTIVE.value, server_default="active"
    )
    last_error: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("work_mode", WorkMode),
        enum_check("seniority", Seniority),
        enum_check("employment_type", EmploymentType),
        enum_check("role_type", RoleType),
        enum_check("origin", JobOrigin),
        Index("uq_jobs_source_id_external_id", "source_id", "external_id", unique=True),
        Index("ix_jobs_company_id", "company_id"),
        # The funnel only ever reads open jobs, so the filter indexes are partial.
        Index("ix_jobs_open_last_seen", "last_seen", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_open_first_seen", "first_seen", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_open_work_mode", "work_mode", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_open_seniority", "seniority", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_open_role_type", "role_type", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_open_industry", "industry", postgresql_where=text("closed_at IS NULL")),
        Index("ix_jobs_country_codes_gin", "country_codes", postgresql_using="gin"),
        Index("ix_jobs_skills_gin", "skills", postgresql_using="gin"),
        Index("ix_jobs_search_vector_gin", "search_vector", postgresql_using="gin"),
        Index(
            "ix_jobs_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_jobs_content_hash", "content_hash"),
        Index(
            "ix_jobs_open_dedupe_key",
            "company_id",
            "dedupe_key",
            postgresql_where=text("closed_at IS NULL"),
        ),
        Index("ix_jobs_duplicate_of", "duplicate_of"),
        Index("ix_jobs_search_head_gin", "search_head", postgresql_using="gin"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("job_sources.id", ondelete="SET NULL")
    )
    external_id: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)  # plain text
    locations: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    country_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(2)), nullable=False, server_default="{}"
    )
    work_mode: Mapped[str | None] = mapped_column(String(32))
    seniority: Mapped[str | None] = mapped_column(String(32))
    employment_type: Mapped[str | None] = mapped_column(String(32))
    role_type: Mapped[str | None] = mapped_column(String(32))
    # Yearly base salary in whole units of salary_currency.
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    salary_max: Mapped[int | None] = mapped_column(BigInteger)
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    industry: Mapped[str | None] = mapped_column(String(64))  # contracts.Industry
    skills: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    summary: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(200))
    embedding_version: Mapped[str | None] = mapped_column(String(32))
    embedding_dim: Mapped[int | None] = mapped_column(SmallInteger)
    embedding_hash: Mapped[str | None] = mapped_column(String(64))  # hash of the embedded text

    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True)
    )

    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Runs in a row in which the posting was missing from its board; closed at 2.
    missed_runs: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    origin: Mapped[str] = mapped_column(
        String(32), nullable=False, default=JobOrigin.PUBLIC.value, server_default="public"
    )

    # --- added by P1-S2 (migration p1s2_jobs) ---------------------------------
    # What the board stated outright: department, workplace, employment, pay.
    source_facts: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # The content_hash and prompt version the structured fields were filled from.
    enriched_hash: Mapped[str | None] = mapped_column(String(64))
    enrichment_version: Mapped[str | None] = mapped_column(String(64))
    # Same company, title, locations and description: the same posting.
    dedupe_key: Mapped[str | None] = mapped_column(String(64))
    # Set on a copy of a posting already indexed from another board; search skips it.
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    search_head: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed(SEARCH_HEAD_SQL, persisted=True)
    )


class IngestRun(Base):
    __tablename__ = "ingest_runs"
    __table_args__ = (Index("ix_ingest_runs_source_id_started_at", "source_id", "started_at"),)

    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("job_sources.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    upserted: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    closed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)

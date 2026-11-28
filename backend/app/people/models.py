"""People tables: profiles, resumes, preferences, employer blocks."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import (
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    ProfileVisibility,
    Seniority,
)
from app.core.db import Base, enum_check
from app.people.status import ResumeParseStatus

EMBEDDING_DIM = 768


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        enum_check("visibility", ProfileVisibility),
        enum_check("seniority", Seniority),
        Index(
            "ix_profiles_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_profiles_country", "country"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # Contact details: readable by a company only after an accepted introduction.
    full_name: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(64))
    links: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")

    headline: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    years_experience: Mapped[float | None] = mapped_column(Float)
    seniority: Mapped[str | None] = mapped_column(String(32))
    current_title: Mapped[str | None] = mapped_column(Text)
    current_company: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(String(2))
    work_authorization: Mapped[str | None] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ProfileVisibility.VISIBLE.value,
        server_default="visible",
    )
    # Hash of everything matching reads; a changed hash means "re-run matching".
    content_hash: Mapped[str | None] = mapped_column(String(64))

    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(200))
    embedding_version: Mapped[str | None] = mapped_column(String(32))
    embedding_dim: Mapped[int | None] = mapped_column(SmallInteger)
    embedding_hash: Mapped[str | None] = mapped_column(String(64))  # hash of the embedded text


class ProfileExperience(Base):
    __tablename__ = "profile_experiences"
    __table_args__ = (
        Index("ix_profile_experiences_profile_id_position", "profile_id", "position"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    company: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    bullets: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")


class ProfileEducation(Base):
    __tablename__ = "profile_education"
    __table_args__ = (Index("ix_profile_education_profile_id_position", "profile_id", "position"),)

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    institution: Mapped[str] = mapped_column(Text, nullable=False)
    degree: Mapped[str | None] = mapped_column(Text)
    field: Mapped[str | None] = mapped_column(Text)
    start_year: Mapped[int | None] = mapped_column(SmallInteger)
    end_year: Mapped[int | None] = mapped_column(SmallInteger)


class ProfileSkill(Base):
    __tablename__ = "profile_skills"
    __table_args__ = (
        Index(
            "uq_profile_skills_profile_id_normalized_name",
            "profile_id",
            "normalized_name",
            unique=True,
        ),
        Index("ix_profile_skills_normalized_name", "normalized_name"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)  # lower case, trimmed
    years: Mapped[float | None] = mapped_column(Float)


class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        Index(
            "uq_resumes_primary_per_profile",
            "profile_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
        Index("ix_resumes_profile_id", "profile_id"),
        Index("ix_resumes_profile_id_sha256", "profile_id", "sha256"),
        enum_check("parse_status", ResumeParseStatus),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    file_key: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(String(200))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    parsed_text: Mapped[str | None] = mapped_column(Text)
    parsed_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # a ProfileData dump
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Added by P1-S3: where the parse task is, and why it failed.
    parse_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResumeParseStatus.PENDING.value,
        server_default="pending",
    )
    parse_error: Mapped[str | None] = mapped_column(Text)
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    parse_prompt_version: Mapped[str | None] = mapped_column(String(64))
    # What the grounding check dropped: [{"field", "value", "reason"}].
    grounding_drops: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)


class Preference(Base):
    __tablename__ = "preferences"
    __table_args__ = (
        enum_check("kind", PreferenceKind),
        enum_check("dimension", PreferenceDimension),
        enum_check("operator", PreferenceOperator),
        Index("ix_preferences_profile_id_active", "profile_id", postgresql_where=text("active")),
        Index("ix_preferences_profile_id", "profile_id"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    operator: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)  # see PreferenceData
    weight: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("1.0"))
    statement: Mapped[str] = mapped_column(Text, nullable=False)  # the person's own words
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("preferences.id", ondelete="SET NULL")
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmployerBlock(Base):
    __tablename__ = "employer_blocks"
    __table_args__ = (
        Index(
            "uq_employer_blocks_profile_id_company_domain",
            "profile_id",
            "company_domain",
            unique=True,
        ),
        Index("ix_employer_blocks_company_domain", "company_domain"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    company_domain: Mapped[str] = mapped_column(String(255), nullable=False)  # lower case

"""Dealbreakers and preferences: what a person will not take and what they lean to."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Self

from pydantic import Field, model_validator

from app.contracts.base import Contract, CountryCode, CurrencyCode
from app.contracts.enums import (
    CompanySize,
    Industry,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    RoleType,
    Seniority,
    WorkMode,
)


class LocationValue(Contract):
    """Countries and/or cities. A job matches when it matches either list."""

    countries: list[CountryCode] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.countries and not self.cities:
            raise ValueError("a location needs at least one country or city")
        return self


class SalaryValue(Contract):
    """A yearly base salary amount, in whole units of ``currency``."""

    amount: int = Field(gt=0)
    currency: CurrencyCode


PreferenceValue = list[str] | str | LocationValue | SalaryValue

_LIST_OPERATORS = {PreferenceOperator.IN, PreferenceOperator.NOT_IN}
_RANGE_OPERATORS = {PreferenceOperator.GTE, PreferenceOperator.LTE}
_LIST_VOCABULARY: dict[PreferenceDimension, set[str]] = {
    PreferenceDimension.INDUSTRY: {member.value for member in Industry},
    PreferenceDimension.WORK_MODE: {member.value for member in WorkMode},
    PreferenceDimension.ROLE_TYPE: {member.value for member in RoleType},
    PreferenceDimension.COMPANY_SIZE: {member.value for member in CompanySize},
    PreferenceDimension.SENIORITY: {member.value for member in Seniority},
}


class PreferenceData(Contract):
    """One rule. The shape of ``value`` depends on ``dimension`` and ``operator``:

    =============  ====================  =========================================
    dimension      operators             value
    =============  ====================  =========================================
    industry       in, not_in            list of ``Industry`` values
    work_mode      in, not_in            list of ``WorkMode`` values
    role_type      in, not_in            list of ``RoleType`` values
    company_size   in, not_in            list of ``CompanySize`` values
    seniority      in, not_in            list of ``Seniority`` values
    seniority      gte, lte              one ``Seniority`` value (a string)
    location       in, not_in            ``LocationValue``
    salary         gte, lte              ``SalaryValue``
    other          matches               free text (a string)
    =============  ====================  =========================================

    ``statement`` is always the person's own words; ``value`` is our reading of
    them. A dealbreaker is a hard rule and its ``weight`` is 1.0. A preference
    is a lean and its ``weight`` (0 to 1) says how much it matters.
    """

    kind: PreferenceKind
    dimension: PreferenceDimension
    operator: PreferenceOperator
    value: PreferenceValue
    weight: float = Field(default=1.0, ge=0.0, le=1.0)
    statement: str = Field(min_length=1)

    @model_validator(mode="after")
    def _value_fits_dimension(self) -> Self:
        dim, op, value = self.dimension, self.operator, self.value

        if dim is PreferenceDimension.OTHER:
            if op is not PreferenceOperator.MATCHES or not isinstance(value, str) or not value:
                raise ValueError("dimension 'other' takes operator 'matches' and a text value")
            return self
        if op is PreferenceOperator.MATCHES:
            raise ValueError("operator 'matches' is only for dimension 'other'")

        if dim is PreferenceDimension.LOCATION:
            if op not in _LIST_OPERATORS or not isinstance(value, LocationValue):
                raise ValueError("location takes 'in' or 'not_in' and a LocationValue")
            return self

        if dim is PreferenceDimension.SALARY:
            if op not in _RANGE_OPERATORS or not isinstance(value, SalaryValue):
                raise ValueError("salary takes 'gte' or 'lte' and a SalaryValue")
            return self

        vocabulary = _LIST_VOCABULARY[dim]
        if op in _RANGE_OPERATORS:
            if dim is not PreferenceDimension.SENIORITY:
                raise ValueError(f"{dim.value} does not support '{op.value}'")
            if not isinstance(value, str) or value not in vocabulary:
                raise ValueError("seniority with 'gte' or 'lte' takes one Seniority value")
            return self

        if not isinstance(value, list) or not value:
            raise ValueError(f"{dim.value} with '{op.value}' takes a non-empty list")
        unknown = [item for item in value if item not in vocabulary]
        if unknown:
            raise ValueError(f"unknown {dim.value} value(s): {unknown}")
        return self


class PreferenceRecord(PreferenceData):
    """A stored preference row. Rows are never edited: a change closes the old
    row (``active`` false, ``superseded_by`` set) and adds a new one."""

    id: uuid.UUID
    profile_id: uuid.UUID
    active: bool
    source_message_id: uuid.UUID | None = None
    superseded_by: uuid.UUID | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

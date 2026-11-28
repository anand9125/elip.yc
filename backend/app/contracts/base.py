"""Base class and small shared types for every contract."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class Contract(BaseModel):
    """Contracts reject unknown fields and can be built from ORM rows."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, str_strip_whitespace=True)


# ISO 3166-1 alpha-2, upper case: "IN", "US", "GB".
CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
# ISO 4217, upper case: "USD", "INR", "EUR".
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]

"""Shapes of a company explanation: what the model returns and what is stored and served."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

EXPLANATION_VERSION = 1


# --- what the model returns (prompt ``company_explain``) ----------------------------


class DraftReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(description="One sentence for the hiring manager.")
    quote: str = Field(description="Exact words copied from the PERSON section.")


class DraftCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(description="What the hiring manager should check, one sentence.")
    quote: str = Field(description="Exact words copied from the ROLE section.")


class DraftAppeal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(description="Why the role might appeal to them, one sentence.")
    want_id: str = Field(description="The id of one WANT (w1, w2...).")


class ExplainDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(description="One short line: why this person is worth a look.")
    reasons: list[DraftReason]
    to_check: list[DraftCheck]
    appeal: list[DraftAppeal]


# --- what is stored and served ------------------------------------------------------


class FitReason(BaseModel):
    text: str
    evidence: str  # words from the company view of the person


class CheckItem(BaseModel):
    text: str
    evidence: str  # words from the role


class AppealItem(BaseModel):
    text: str
    want: str  # the shareable want it rests on, e.g. "open to hybrid work"
    source: str  # "model" or "code" (the role's fields meet the want)


class CompanyExplanation(BaseModel):
    """One shortlisted person, explained for the company. Nothing in it is private."""

    version: int = EXPLANATION_VERSION
    headline: str
    reasons: list[FitReason] = Field(default_factory=list)
    to_check: list[CheckItem] = Field(default_factory=list)
    appeal: list[AppealItem] = Field(default_factory=list)
    wants: list[str] = Field(default_factory=list)  # every shareable want of the person
    dropped: int = 0  # model lines removed by the grounding check
    prompt_version: str | None = None

    def appeal_text(self) -> str | None:
        return " ".join(a.text for a in self.appeal) or None

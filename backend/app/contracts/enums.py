"""Every enumerated value in the system. Stored as text with a CHECK constraint."""

from __future__ import annotations

from enum import StrEnum

# --- identity ---------------------------------------------------------------


class UserRole(StrEnum):
    CANDIDATE = "candidate"
    COMPANY_MEMBER = "company_member"
    ADMIN = "admin"


class AuthProvider(StrEnum):
    EMAIL_OTP = "email_otp"
    GOOGLE = "google"


# --- people -----------------------------------------------------------------


class ProfileVisibility(StrEnum):
    VISIBLE = "visible"
    HIDDEN = "hidden"


class PreferenceKind(StrEnum):
    DEALBREAKER = "dealbreaker"
    PREFERENCE = "preference"


class PreferenceDimension(StrEnum):
    INDUSTRY = "industry"
    WORK_MODE = "work_mode"
    LOCATION = "location"
    SENIORITY = "seniority"
    SALARY = "salary"
    ROLE_TYPE = "role_type"
    COMPANY_SIZE = "company_size"
    OTHER = "other"


class PreferenceOperator(StrEnum):
    IN = "in"  # the job's value must be one of the listed values
    NOT_IN = "not_in"  # the job's value must not be one of the listed values
    GTE = "gte"  # the job's value must be at least this (seniority, salary)
    LTE = "lte"  # the job's value must be at most this (seniority, salary)
    MATCHES = "matches"  # free text, judged by the LLM only (dimension `other`)


# --- jobs -------------------------------------------------------------------


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class Seniority(StrEnum):
    """One ladder, lowest to highest. Compare with :data:`SENIORITY_RANK`."""

    INTERN = "intern"
    ENTRY = "entry"
    MID = "mid"
    SENIOR = "senior"
    STAFF = "staff"  # staff, principal, lead individual contributors
    MANAGER = "manager"
    DIRECTOR = "director"
    EXECUTIVE = "executive"  # VP and C-level


SENIORITY_RANK: dict[Seniority, int] = {level: rank for rank, level in enumerate(Seniority)}


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"


class RoleType(StrEnum):
    """The job function. Matches the preference dimension ``role_type``."""

    ENGINEERING = "engineering"
    DATA = "data"
    DESIGN = "design"
    PRODUCT = "product"
    SALES = "sales"
    MARKETING = "marketing"
    OPERATIONS = "operations"
    CUSTOMER_SUCCESS = "customer_success"
    FINANCE = "finance"
    PEOPLE = "people"
    LEGAL = "legal"
    RESEARCH = "research"
    OTHER = "other"


class Industry(StrEnum):
    """Controlled vocabulary for ``jobs.industry`` and ``companies.industry``.

    Kept in the contract only (no CHECK constraint) so it can grow without a
    migration.
    """

    AI = "ai"
    FINTECH = "fintech"
    DEVELOPER_TOOLS = "developer_tools"
    DATA_INFRASTRUCTURE = "data_infrastructure"
    SAAS = "saas"
    PRODUCTIVITY = "productivity"
    ECOMMERCE = "ecommerce"
    MARKETPLACE = "marketplace"
    CONSUMER = "consumer"
    SOCIAL = "social"
    MEDIA = "media"
    GAMING = "gaming"
    HEALTHCARE = "healthcare"
    BIOTECH = "biotech"
    EDUCATION = "education"
    SECURITY = "security"
    CRYPTO = "crypto"
    HARDWARE = "hardware"
    AUTOMOTIVE = "automotive"
    AEROSPACE = "aerospace"
    CLIMATE = "climate"
    LOGISTICS = "logistics"
    TRAVEL = "travel"
    REAL_ESTATE = "real_estate"
    HR_TECH = "hr_tech"
    LEGAL_TECH = "legal_tech"
    GOVERNMENT = "government"
    TELECOM = "telecom"
    OTHER = "other"


class CompanySize(StrEnum):
    """Head count bands."""

    S1_10 = "1-10"
    S11_50 = "11-50"
    S51_200 = "51-200"
    S201_1000 = "201-1000"
    S1001_5000 = "1001-5000"
    S5001_PLUS = "5001+"


COMPANY_SIZE_RANK: dict[CompanySize, int] = {size: rank for rank, size in enumerate(CompanySize)}


class JobSourceKind(StrEnum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    HOSTED = "hosted"


class JobSourceStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    FAILING = "failing"


class JobOrigin(StrEnum):
    PUBLIC = "public"
    HOSTED = "hosted"


# --- matching ---------------------------------------------------------------


class MatchSubjectKind(StrEnum):
    PROFILE = "profile"
    JOB = "job"


class MatchTrigger(StrEnum):
    DAILY = "daily"
    ON_DEMAND = "on_demand"
    PREFERENCE_CHANGE = "preference_change"


class MatchStatus(StrEnum):
    KEPT = "kept"
    RULED_OUT = "ruled_out"


class MatchLabel(StrEnum):
    STRONG_FIT = "strong_fit"
    FIT = "fit"
    STRETCH = "stretch"


class MatchFeedbackAction(StrEnum):
    SAVED = "saved"
    DISMISSED = "dismissed"
    APPLIED = "applied"
    NOT_FOR_ME = "not_for_me"
    # Where a saved job has got to, as the person tracks it (the Tracker board).
    READY = "ready"
    INTERVIEW = "interview"
    OFFER = "offer"
    CLOSED = "closed"


class TrackerStage(StrEnum):
    """Where a job is on the person's Tracker board."""

    SAVED = "saved"
    READY = "ready"
    APPLIED = "applied"
    INTERVIEW = "interview"
    OFFER = "offer"
    CLOSED = "closed"


# --- agent ------------------------------------------------------------------


class ConversationSide(StrEnum):
    CANDIDATE = "candidate"
    COMPANY = "company"


class ConversationSubjectKind(StrEnum):
    PROFILE = "profile"
    ROLE = "role"


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


# --- delivery ---------------------------------------------------------------


class DigestStatus(StrEnum):
    SENT = "sent"
    EMPTY = "empty"
    FAILED = "failed"


class TailoredResumeStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApplicationChannel(StrEnum):
    HOSTED = "hosted"
    EXTERNAL = "external"


class ApplicationStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    WITHDRAWN = "withdrawn"
    REJECTED = "rejected"
    HIRED = "hired"


# --- companies --------------------------------------------------------------


class OrganizationAccess(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"


class OrgMemberRole(StrEnum):
    OWNER = "owner"
    MEMBER = "member"


class RoleStatus(StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    PAUSED = "paused"
    CLOSED = "closed"


class IntroductionStatus(StrEnum):
    REQUESTED = "requested"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"


class HireStatus(StrEnum):
    REPORTED = "reported"
    INVOICED = "invoiced"
    PAID = "paid"
    REFUNDED = "refunded"
    WAIVED_PRIOR_CONTACT = "waived_prior_contact"
    VOID = "void"  # P3-S5


# --- quality ----------------------------------------------------------------


class LlmCallKind(StrEnum):
    CHAT = "chat"
    STRUCTURED = "structured"
    EMBED = "embed"


class LlmCallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"


class EvalRunStatus(StrEnum):
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"

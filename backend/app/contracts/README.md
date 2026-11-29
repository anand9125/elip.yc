# Contracts

This file is the interface between modules. If you are building a module,
this is what you may rely on from the others and what they rely on from you.

Three things cross a module boundary, and nothing else does:

1. **Contract types** in `app/contracts` (Pydantic v2). Import them from the
   package: `from app.contracts import JobData, JudgeVerdict`.
2. **Service functions** in another module's `service.py`. Never import a
   module's `models.py`, `api.py` or `tasks.py` from outside it, and never
   query its tables.
3. **The gateway** in `app/llm`, for every LLM and embedding call.

The reference sections further down are generated from the code
(`uv run python -m scripts.contracts_doc`), and a test fails when they are
out of date. If a contract has to change, change the code, regenerate, and
list the change under "Change requests" in your report: other sessions are
coding against the same types.

## Rules that hold for every contract

- Every type extends `Contract`: unknown fields are rejected
  (`extra="forbid"`), strings are stripped, and a type can be built from an
  ORM row with `Model.model_validate(row)` (`from_attributes=True`).
- Enumerated values are `StrEnum`s and are stored as plain text with a CHECK
  constraint. In JSON they are their string values.
- `CountryCode` is ISO 3166-1 alpha-2 in upper case (`"IN"`, `"US"`).
  `CurrencyCode` is ISO 4217 in upper case (`"INR"`, `"USD"`).
- Ids are UUIDv7 (`app.core.ids.uuid7`). Timestamps are timezone-aware UTC.
- Money is a whole number of units of its currency, per year, base salary
  only: `salary_min=4000000, salary_currency="INR"` is 40 lakh a year.
- Dates on experiences have month precision; the day is always 1.
- `*Data` is the shape something is created from. `*Record` is the stored
  thing: the same fields plus `id`, timestamps and lifecycle fields.

## How the types fit together

```
resume ──parse──► ProfileData ──store──► ProfileRecord ─┐
                                  (company view) CompanyProfileView
person's words ─► PreferenceData ─store─► PreferenceRecord ─┤
                                                             ▼
posting ──clean──► JobData ──store──► JobRecord ──► JobSearchHit ──► judge
                                                             │
                                              JudgeVerdict ──┘
                                                   │
                                  MatchData ──store──► MatchRecord
                                                   │
                                            MatchRunResult
```

### Preferences

A `PreferenceData` is one rule. `kind` says whether it is a hard rule
(`dealbreaker`) or a lean (`preference`). `statement` is always the person's
own words; `dimension`, `operator` and `value` are our reading of them, and
the shape of `value` depends on the other two:

| `dimension` | `operator` | `value` | Example statement |
|---|---|---|---|
| `industry` | `in`, `not_in` | list of `Industry` values | "No fintech or crypto" |
| `work_mode` | `in`, `not_in` | list of `WorkMode` values | "Remote or hybrid only" |
| `role_type` | `in`, `not_in` | list of `RoleType` values | "Not a sales job" |
| `company_size` | `in`, `not_in` | list of `CompanySize` values | "I like small teams" |
| `seniority` | `in`, `not_in` | list of `Seniority` values | "Senior or staff" |
| `seniority` | `gte`, `lte` | one `Seniority` value | "Nothing below senior" |
| `location` | `in`, `not_in` | `LocationValue` | "Bengaluru or anywhere in Europe" |
| `salary` | `gte`, `lte` | `SalaryValue` | "At least 40 lakh" |
| `other` | `matches` | free text | "No on-call rotations" |

`PreferenceData` validates this table, so an invalid combination cannot be
stored. The union of the allowed value shapes is the type alias
`PreferenceValue` (`list[str] | str | LocationValue | SalaryValue`). Every dimension except `other` can be turned into a
`JobSearchFilters` field and so into SQL; `other` can only be judged by the
LLM. Ordered comparisons use `SENIORITY_RANK` and `COMPANY_SIZE_RANK`.

A dealbreaker's `weight` is 1.0. A preference's `weight` is 0 to 1.

A stored row (`PreferenceRecord`) is never edited. A change closes the old
row (`active=False`, `closed_at` and `superseded_by` set) and adds a new one
(decision B5). A match that a dealbreaker ruled out points at the row that did
it through `MatchData.ruled_out_by`.

### Job search filters

`JobSearchFilters` is how dealbreakers become SQL. Each list is "any of" and
an empty list means "no filter". There is an include list and an exclude list
for most fields, so `not_in` maps to `exclude_*` and `in` maps to the plain
field. `gte`/`lte` on seniority become a list of the allowed `Seniority`
values. `exclude_company_domains` takes the person's employer blocks.

A job whose value for a filtered field is unknown passes an include filter
when `include_unknown` is true (the default) and always passes an exclude
filter: the hard filter must not drop a job only because ingestion could not
tell. The judge then lists the unknown under `to_check`.

### The judge's verdict and the match

`JudgeVerdict` is the structured output of the judge. `status` is `kept` or
`ruled_out`. A kept verdict has a `label`; a ruled-out verdict has a
`ruled_out_reason`; the type enforces both, and the gateway's repair retry
covers a model that forgets. `MatchData` is the verdict plus the pair it is
about, a `score` and `ruled_out_by`. `MatchRecord` is the stored row, unique
on `(profile_id, job_id)`.

### The texts we embed

`job_embedding_text` and `profile_embedding_text` (each takes the `*Data`
object) build the
compact text that is embedded for a job and for a profile (decision B13).
Use them for every stored vector so documents embedded by different modules
stay comparable. `content_hash` (over any number of text parts) is the SHA-256 used for
`jobs.content_hash`, `profiles.content_hash` and the `embedding_hash` columns.

## Calling a service

Every service function is `async`, takes the caller's `AsyncSession` first,
and works inside the caller's transaction; it never commits. Get a session
from the `get_session` dependency in a route, or `session_scope()` in a task.

```python
from app.contracts import JobSearchFilters, WorkMode
from app.jobs import service as jobs

hits = await jobs.search(
    session,
    query="backend engineer payments",
    filters=JobSearchFilters(work_modes=[WorkMode.REMOTE], exclude_company_domains=["acme.com"]),
    limit=200,
)
```

Until a module is built its functions raise `NotImplementedError`, which the
API turns into a 501. Code against the signature and use the fixtures.

Errors are `app.core.errors.AppError` subclasses: `NotFoundError` for a
missing id, `ForbiddenError` for something the caller may not see.

## Calling the gateway

```python
from app import llm

text = await llm.chat(messages, purpose="agent.reply")
async for piece in llm.chat_stream(messages, purpose="agent.reply"):
    ...
verdict = await llm.structured(
    messages, JudgeVerdict, purpose="match.judge", prompt_version="judge-v1", model="smart"
)
vectors = await llm.embed(texts, kind="document", lane="bulk", purpose="jobs.embed")
spec = llm.embedding_spec()  # write spec.model, spec.version, spec.dim beside the vector
```

- `messages` is a list of `{"role": "system" | "user" | "assistant", "content": str}`.
- `purpose` is required. It names the call site and is how costs are grouped.
- `model` is `"smart"` (default, `LLM_MODEL_SMART`), `"fast"` (`LLM_MODEL_FAST`)
  or an explicit model name.
- `prompt_version` is stored on the `llm_calls` row. Pass it for every prompt
  that lives in a file.
- Each call writes exactly one `llm_calls` row, in its own transaction.
- `llm.embed` returns unit vectors of 768 dimensions. `kind` adds the
  `search_document:` or `search_query:` prefix. `lane="interactive"` is for
  a user who is waiting; `lane="bulk"` is for ingestion and backfills.
- Vectors from different `embedding_model` values must never be compared
  (decision B12). Store `llm.embedding_spec()` beside every vector and filter
  on it when searching.

In tests the fake provider is active (`LLM_PROVIDER=fake`,
`EMBEDDING_PROVIDER=fake`): replies are deterministic and nothing leaves the
machine. Register the reply a test needs:

```python
from app import llm

llm.fake_llm.on_chat("agent.reply", "Understood.")
llm.fake_llm.on_structured(
    "match.judge", JudgeVerdict(status="kept", label="fit", headline_reason="...")
)
llm.fake_llm.on_structured("match.judge", lambda messages: {...})  # a function of the prompt
```

Without a registered reply, `chat` returns a fixed function of the prompt and
`structured` returns a minimal valid instance built from the schema's field
types. A schema whose validators need particular values (such as
`JudgeVerdict`) has no default: register one. `llm.fake_embedding(text)` is
the fake vector: a 768-dimension unit vector built from hashes of the text's
words, so texts that share words are close and retrieval tests mean something.

<!-- generated:start (python -m scripts.contracts_doc) -->

## Reference

Everything below is generated from the code.

### Enums

| Enum | Values |
|---|---|
| `UserRole` | `candidate`, `company_member`, `admin` |
| `AuthProvider` | `email_otp`, `google` |
| `ProfileVisibility` | `visible`, `hidden` |
| `PreferenceKind` | `dealbreaker`, `preference` |
| `PreferenceDimension` | `industry`, `work_mode`, `location`, `seniority`, `salary`, `role_type`, `company_size`, `other` |
| `PreferenceOperator` | `in`, `not_in`, `gte`, `lte`, `matches` |
| `WorkMode` | `remote`, `hybrid`, `onsite` |
| `Seniority` | `intern`, `entry`, `mid`, `senior`, `staff`, `manager`, `director`, `executive` |
| `EmploymentType` | `full_time`, `part_time`, `contract`, `internship`, `temporary` |
| `RoleType` | `engineering`, `data`, `design`, `product`, `sales`, `marketing`, `operations`, `customer_success`, `finance`, `people`, `legal`, `research`, `other` |
| `Industry` | `ai`, `fintech`, `developer_tools`, `data_infrastructure`, `saas`, `productivity`, `ecommerce`, `marketplace`, `consumer`, `social`, `media`, `gaming`, `healthcare`, `biotech`, `education`, `security`, `crypto`, `hardware`, `automotive`, `aerospace`, `climate`, `logistics`, `travel`, `real_estate`, `hr_tech`, `legal_tech`, `government`, `telecom`, `other` |
| `CompanySize` | `1-10`, `11-50`, `51-200`, `201-1000`, `1001-5000`, `5001+` |
| `JobSourceKind` | `greenhouse`, `lever`, `ashby`, `hosted` |
| `JobSourceStatus` | `active`, `paused`, `failing` |
| `JobOrigin` | `public`, `hosted` |
| `MatchSubjectKind` | `profile`, `job` |
| `MatchTrigger` | `daily`, `on_demand`, `preference_change` |
| `MatchStatus` | `kept`, `ruled_out` |
| `MatchLabel` | `strong_fit`, `fit`, `stretch` |
| `MatchFeedbackAction` | `saved`, `dismissed`, `applied`, `not_for_me`, `ready`, `interview`, `offer`, `closed` |
| `TrackerStage` | `saved`, `ready`, `applied`, `interview`, `offer`, `closed` |
| `ConversationSide` | `candidate`, `company` |
| `ConversationSubjectKind` | `profile`, `role` |
| `MessageRole` | `system`, `user`, `assistant`, `tool` |
| `DigestStatus` | `sent`, `empty`, `failed` |
| `TailoredResumeStatus` | `draft`, `approved`, `rejected` |
| `ApplicationChannel` | `hosted`, `external` |
| `ApplicationStatus` | `draft`, `submitted`, `withdrawn`, `rejected`, `hired` |
| `OrganizationAccess` | `pending`, `approved` |
| `OrgMemberRole` | `owner`, `member` |
| `RoleStatus` | `draft`, `open`, `paused`, `closed` |
| `IntroductionStatus` | `requested`, `accepted`, `declined`, `expired` |
| `HireStatus` | `reported`, `invoiced`, `paid`, `refunded`, `waived_prior_contact`, `void` |
| `LlmCallKind` | `chat`, `structured`, `embed` |
| `LlmCallStatus` | `ok`, `error` |
| `EvalRunStatus` | `running`, `passed`, `failed`, `error` |

### Profiles

#### `ProfileData`

The structured profile. Resume parsing (P1-S3) produces exactly this.

| Field | Type | Default | Rules |
|---|---|---|---|
| `contact` | `ContactData` | `ContactData()` |  |
| `headline` | `str \| None` | `None` |  |
| `summary` | `str \| None` | `None` |  |
| `years_experience` | `float \| None` | `None` | ge=0, le=60 |
| `seniority` | `Seniority \| None` | `None` |  |
| `current_title` | `str \| None` | `None` |  |
| `current_company` | `str \| None` | `None` |  |
| `location` | `str \| None` | `None` |  |
| `country` | `CountryCode \| None` | `None` |  |
| `work_authorization` | `str \| None` | `None` |  |
| `experiences` | `list[ExperienceData]` | `[]` |  |
| `education` | `list[EducationData]` | `[]` |  |
| `skills` | `list[SkillData]` | `[]` |  |

#### `ContactData`

Contact details. Never shown to a company before an accepted introduction.

| Field | Type | Default | Rules |
|---|---|---|---|
| `full_name` | `str \| None` | `None` |  |
| `email` | `str \| None` | `None` |  |
| `phone` | `str \| None` | `None` |  |
| `links` | `list[str]` | `[]` |  |

#### `ExperienceData`



| Field | Type | Default | Rules |
|---|---|---|---|
| `company` | `str` | required |  |
| `title` | `str` | required |  |
| `location` | `str \| None` | `None` |  |
| `start_date` | `date \| None` | `None` |  |
| `end_date` | `date \| None` | `None` |  |
| `is_current` | `bool` | `False` |  |
| `bullets` | `list[str]` | `[]` |  |

#### `EducationData`



| Field | Type | Default | Rules |
|---|---|---|---|
| `institution` | `str` | required |  |
| `degree` | `str \| None` | `None` |  |
| `field` | `str \| None` | `None` |  |
| `start_year` | `int \| None` | `None` | ge=1950, le=2100 |
| `end_year` | `int \| None` | `None` | ge=1950, le=2100 |

#### `SkillData`



| Field | Type | Default | Rules |
|---|---|---|---|
| `name` | `str` | required |  |
| `years` | `float \| None` | `None` | ge=0, le=60 |

#### `ProfileRecord` (extends `ProfileData`)

A stored profile, as its owner sees it.

| Field | Type | Default | Rules |
|---|---|---|---|
| `contact` | `ContactData` | `ContactData()` |  |
| `headline` | `str \| None` | `None` |  |
| `summary` | `str \| None` | `None` |  |
| `years_experience` | `float \| None` | `None` | ge=0, le=60 |
| `seniority` | `Seniority \| None` | `None` |  |
| `current_title` | `str \| None` | `None` |  |
| `current_company` | `str \| None` | `None` |  |
| `location` | `str \| None` | `None` |  |
| `country` | `CountryCode \| None` | `None` |  |
| `work_authorization` | `str \| None` | `None` |  |
| `experiences` | `list[ExperienceData]` | `[]` |  |
| `education` | `list[EducationData]` | `[]` |  |
| `skills` | `list[SkillData]` | `[]` |  |
| `id` | `UUID` | required |  |
| `user_id` | `UUID` | required |  |
| `visibility` | `ProfileVisibility` | required |  |
| `content_hash` | `str \| None` | `None` |  |
| `created_at` | `datetime` | required |  |
| `updated_at` | `datetime` | required |  |

#### `CompanyProfileView`

A profile as a company may see it: no contact details, ever.

| Field | Type | Default | Rules |
|---|---|---|---|
| `id` | `UUID` | required |  |
| `headline` | `str \| None` | `None` |  |
| `summary` | `str \| None` | `None` |  |
| `years_experience` | `float \| None` | `None` |  |
| `seniority` | `Seniority \| None` | `None` |  |
| `current_title` | `str \| None` | `None` |  |
| `current_company` | `str \| None` | `None` |  |
| `location` | `str \| None` | `None` |  |
| `country` | `CountryCode \| None` | `None` |  |
| `work_authorization` | `str \| None` | `None` |  |
| `experiences` | `list[ExperienceData]` | `[]` |  |
| `education` | `list[EducationData]` | `[]` |  |
| `skills` | `list[SkillData]` | `[]` |  |

#### `ProfileSearchFilters`

Filters for the company-side search over profiles.

| Field | Type | Default | Rules |
|---|---|---|---|
| `countries` | `list[CountryCode]` | `[]` |  |
| `seniorities` | `list[Seniority]` | `[]` |  |
| `min_years_experience` | `float \| None` | `None` | ge=0 |
| `exclude_profile_ids` | `list[UUID]` | `[]` |  |

#### `ProfileSearchHit`



| Field | Type | Default | Rules |
|---|---|---|---|
| `profile` | `CompanyProfileView` | required |  |
| `score` | `float` | required |  |
| `vector_score` | `float \| None` | `None` |  |

### Preferences

#### `PreferenceData`

One rule. The shape of ``value`` depends on ``dimension`` and ``operator``:

| Field | Type | Default | Rules |
|---|---|---|---|
| `kind` | `PreferenceKind` | required |  |
| `dimension` | `PreferenceDimension` | required |  |
| `operator` | `PreferenceOperator` | required |  |
| `value` | `list[str] \| str \| LocationValue \| SalaryValue` | required |  |
| `weight` | `float` | `1.0` | ge=0.0, le=1.0 |
| `statement` | `str` | required | min_length=1 |

#### `LocationValue`

Countries and/or cities. A job matches when it matches either list.

| Field | Type | Default | Rules |
|---|---|---|---|
| `countries` | `list[CountryCode]` | `[]` |  |
| `cities` | `list[str]` | `[]` |  |

#### `SalaryValue`

A yearly base salary amount, in whole units of ``currency``.

| Field | Type | Default | Rules |
|---|---|---|---|
| `amount` | `int` | required | gt=0 |
| `currency` | `CurrencyCode` | required |  |

#### `PreferenceRecord` (extends `PreferenceData`)

A stored preference row. Rows are never edited: a change closes the old row (``active`` false, ``superseded_by`` set) and adds a new one.

| Field | Type | Default | Rules |
|---|---|---|---|
| `kind` | `PreferenceKind` | required |  |
| `dimension` | `PreferenceDimension` | required |  |
| `operator` | `PreferenceOperator` | required |  |
| `value` | `list[str] \| str \| LocationValue \| SalaryValue` | required |  |
| `weight` | `float` | `1.0` | ge=0.0, le=1.0 |
| `statement` | `str` | required | min_length=1 |
| `id` | `UUID` | required |  |
| `profile_id` | `UUID` | required |  |
| `active` | `bool` | required |  |
| `source_message_id` | `UUID \| None` | `None` |  |
| `superseded_by` | `UUID \| None` | `None` |  |
| `closed_at` | `datetime \| None` | `None` |  |
| `created_at` | `datetime` | required |  |
| `updated_at` | `datetime` | required |  |

### Jobs

#### `JobData`

A cleaned job posting. Ingestion (P1-S2) produces exactly this, and the fixtures in ``backend/fixtures/jobs`` are stored in this shape.

| Field | Type | Default | Rules |
|---|---|---|---|
| `company` | `CompanyData` | required |  |
| `source` | `JobSourceKind` | required |  |
| `board_token` | `str \| None` | `None` |  |
| `external_id` | `str \| None` | `None` |  |
| `url` | `str \| None` | `None` |  |
| `title` | `str` | required |  |
| `description` | `str` | required |  |
| `locations` | `list[str]` | `[]` |  |
| `country_codes` | `list[CountryCode]` | `[]` |  |
| `work_mode` | `WorkMode \| None` | `None` |  |
| `seniority` | `Seniority \| None` | `None` |  |
| `employment_type` | `EmploymentType \| None` | `None` |  |
| `role_type` | `RoleType \| None` | `None` |  |
| `salary_min` | `int \| None` | `None` | ge=0 |
| `salary_max` | `int \| None` | `None` | ge=0 |
| `salary_currency` | `CurrencyCode \| None` | `None` |  |
| `industry` | `Industry \| None` | `None` |  |
| `skills` | `list[str]` | `[]` |  |
| `summary` | `str \| None` | `None` |  |
| `origin` | `JobOrigin` | `'public'` |  |
| `posted_at` | `datetime \| None` | `None` |  |

#### `CompanyData`



| Field | Type | Default | Rules |
|---|---|---|---|
| `name` | `str` | required |  |
| `domain` | `str \| None` | `None` |  |
| `logo_url` | `str \| None` | `None` |  |
| `industry` | `Industry \| None` | `None` |  |
| `size` | `CompanySize \| None` | `None` |  |
| `is_customer` | `bool` | `False` |  |

#### `JobRecord` (extends `JobData`)

A stored job.

| Field | Type | Default | Rules |
|---|---|---|---|
| `company` | `CompanyData` | required |  |
| `source` | `JobSourceKind` | required |  |
| `board_token` | `str \| None` | `None` |  |
| `external_id` | `str \| None` | `None` |  |
| `url` | `str \| None` | `None` |  |
| `title` | `str` | required |  |
| `description` | `str` | required |  |
| `locations` | `list[str]` | `[]` |  |
| `country_codes` | `list[CountryCode]` | `[]` |  |
| `work_mode` | `WorkMode \| None` | `None` |  |
| `seniority` | `Seniority \| None` | `None` |  |
| `employment_type` | `EmploymentType \| None` | `None` |  |
| `role_type` | `RoleType \| None` | `None` |  |
| `salary_min` | `int \| None` | `None` | ge=0 |
| `salary_max` | `int \| None` | `None` | ge=0 |
| `salary_currency` | `CurrencyCode \| None` | `None` |  |
| `industry` | `Industry \| None` | `None` |  |
| `skills` | `list[str]` | `[]` |  |
| `summary` | `str \| None` | `None` |  |
| `origin` | `JobOrigin` | `'public'` |  |
| `posted_at` | `datetime \| None` | `None` |  |
| `id` | `UUID` | required |  |
| `company_id` | `UUID` | required |  |
| `content_hash` | `str` | required |  |
| `first_seen` | `datetime` | required |  |
| `last_seen` | `datetime` | required |  |
| `closed_at` | `datetime \| None` | `None` |  |

#### `JobSearchFilters`

Hard filters for job search. Lists are "any of"; an empty list means no filter.

| Field | Type | Default | Rules |
|---|---|---|---|
| `open_only` | `bool` | `True` |  |
| `origin` | `JobOrigin \| None` | `None` |  |
| `countries` | `list[CountryCode]` | `[]` |  |
| `cities` | `list[str]` | `[]` |  |
| `work_modes` | `list[WorkMode]` | `[]` |  |
| `seniorities` | `list[Seniority]` | `[]` |  |
| `employment_types` | `list[EmploymentType]` | `[]` |  |
| `role_types` | `list[RoleType]` | `[]` |  |
| `industries` | `list[Industry]` | `[]` |  |
| `company_sizes` | `list[CompanySize]` | `[]` |  |
| `exclude_countries` | `list[CountryCode]` | `[]` |  |
| `exclude_cities` | `list[str]` | `[]` |  |
| `exclude_work_modes` | `list[WorkMode]` | `[]` |  |
| `exclude_seniorities` | `list[Seniority]` | `[]` |  |
| `exclude_role_types` | `list[RoleType]` | `[]` |  |
| `exclude_industries` | `list[Industry]` | `[]` |  |
| `exclude_company_sizes` | `list[CompanySize]` | `[]` |  |
| `exclude_company_domains` | `list[str]` | `[]` |  |
| `exclude_company_ids` | `list[UUID]` | `[]` |  |
| `exclude_job_ids` | `list[UUID]` | `[]` |  |
| `salary_min` | `int \| None` | `None` | ge=0 |
| `salary_max` | `int \| None` | `None` | ge=0 |
| `salary_currency` | `CurrencyCode \| None` | `None` |  |
| `first_seen_after` | `datetime \| None` | `None` |  |
| `include_unknown` | `bool` | `True` |  |

#### `JobSearchHit`



| Field | Type | Default | Rules |
|---|---|---|---|
| `job` | `JobRecord` | required |  |
| `score` | `float` | required |  |
| `vector_score` | `float \| None` | `None` |  |
| `text_score` | `float \| None` | `None` |  |

### Matches

#### `JudgeVerdict`

What the judge (an LLM, structured output) says about one person and one job.

| Field | Type | Default | Rules |
|---|---|---|---|
| `status` | `MatchStatus` | required |  |
| `label` | `MatchLabel \| None` | `None` |  |
| `headline_reason` | `str` | required |  |
| `reasons` | `list[str]` | `[]` |  |
| `gaps` | `list[str]` | `[]` |  |
| `to_check` | `list[str]` | `[]` |  |
| `appeal` | `str \| None` | `None` |  |
| `ruled_out_reason` | `str \| None` | `None` |  |

#### `MatchData` (extends `JudgeVerdict`)

One person and one job, with the decision and its reasons.

| Field | Type | Default | Rules |
|---|---|---|---|
| `status` | `MatchStatus` | required |  |
| `label` | `MatchLabel \| None` | `None` |  |
| `headline_reason` | `str` | required |  |
| `reasons` | `list[str]` | `[]` |  |
| `gaps` | `list[str]` | `[]` |  |
| `to_check` | `list[str]` | `[]` |  |
| `appeal` | `str \| None` | `None` |  |
| `ruled_out_reason` | `str \| None` | `None` |  |
| `profile_id` | `UUID` | required |  |
| `job_id` | `UUID` | required |  |
| `score` | `float \| None` | `None` |  |
| `ruled_out_by` | `UUID \| None` | `None` |  |
| `held_back` | `bool` | `False` |  |

#### `MatchRecord` (extends `MatchData`)

A stored match. Unique on (profile_id, job_id).

| Field | Type | Default | Rules |
|---|---|---|---|
| `status` | `MatchStatus` | required |  |
| `label` | `MatchLabel \| None` | `None` |  |
| `headline_reason` | `str` | required |  |
| `reasons` | `list[str]` | `[]` |  |
| `gaps` | `list[str]` | `[]` |  |
| `to_check` | `list[str]` | `[]` |  |
| `appeal` | `str \| None` | `None` |  |
| `ruled_out_reason` | `str \| None` | `None` |  |
| `profile_id` | `UUID` | required |  |
| `job_id` | `UUID` | required |  |
| `score` | `float \| None` | `None` |  |
| `ruled_out_by` | `UUID \| None` | `None` |  |
| `held_back` | `bool` | `False` |  |
| `id` | `UUID` | required |  |
| `run_id` | `UUID \| None` | `None` |  |
| `created_at` | `datetime` | required |  |
| `updated_at` | `datetime` | required |  |

#### `FunnelCounts`

How many candidates were left after each funnel stage.

| Field | Type | Default | Rules |
|---|---|---|---|
| `eligible` | `int` | `0` |  |
| `removed_by_dealbreaker` | `int` | `0` |  |
| `retrieved` | `int` | `0` |  |
| `reranked` | `int` | `0` |  |
| `judged` | `int` | `0` |  |
| `judge_cache_hits` | `int` | `0` |  |
| `kept` | `int` | `0` |  |
| `ruled_out` | `int` | `0` |  |
| `removed_by_location` | `int` | `0` |  |
| `unreachable_in_retrieval` | `int` | `0` |  |
| `collapsed_duplicates` | `int` | `0` |  |
| `capped_per_company` | `int` | `0` |  |
| `held_back` | `int` | `0` |  |

#### `MatchRunResult`



| Field | Type | Default | Rules |
|---|---|---|---|
| `run_id` | `UUID` | required |  |
| `subject_kind` | `MatchSubjectKind` | required |  |
| `subject_id` | `UUID` | required |  |
| `trigger` | `MatchTrigger` | required |  |
| `skipped` | `bool` | `False` |  |
| `counts` | `FunnelCounts` | `FunnelCounts()` |  |
| `cost_usd` | `float` | `0.0` |  |
| `duration_ms` | `int` | `0` |  |
| `matches` | `list[MatchRecord]` | `[]` |  |

## Service signatures

### `jobs.service` (`app/jobs/service.py`)

#### `jobs.service.search`

```python
async def search(
    session: AsyncSession,
    *,
    query: str | None = None,
    embedding: list[float] | None = None,
    filters: JobSearchFilters | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[JobSearchHit]:
```

Hybrid search over jobs, best first.

Two legs, merged by reciprocal rank fusion: vector similarity against
``embedding`` (a 768-dimension query vector) and full-text search for
``query``. When only ``query`` is given it is also embedded here
(``kind="query"``, interactive lane). With neither, jobs are filtered
only and ordered newest first.

``filters`` are applied before ranking. The default filters return open
jobs only. ``limit`` is capped at 500.

#### `jobs.service.count`

```python
async def count(session: AsyncSession, filters: JobSearchFilters | None = None) -> int:
```

How many jobs pass ``filters``. The funnel uses it for its stage counts.

#### `jobs.service.get`

```python
async def get(session: AsyncSession, job_id: uuid.UUID) -> JobRecord:
```

One job, open or closed. Raises ``NotFoundError`` when there is none.

#### `jobs.service.get_many`

```python
async def get_many(session: AsyncSession, job_ids: Sequence[uuid.UUID]) -> list[JobRecord]:
```

Jobs by id, in the order asked for. Ids with no job are left out.

#### `jobs.service.ensure_company`

```python
async def ensure_company(session: AsyncSession, company: CompanyData) -> uuid.UUID:
```

The ``companies`` row for this domain (or, without a domain, a new one),
marked as a customer. Returns its id.

#### `jobs.service.create_hosted_job`

```python
async def create_hosted_job(
    session: AsyncSession, company_id: uuid.UUID, data: JobData
) -> JobRecord:
```

Store an open ``hosted`` job for the company from ``data`` and embed it.

#### `jobs.service.update_hosted_job`

```python
async def update_hosted_job(session: AsyncSession, job_id: uuid.UUID, data: JobData) -> JobRecord:
```

Rewrite a hosted job from ``data`` (new content hash; re-embedded when the
text changed). Reopens it when it was closed. Raises ``NotFoundError`` when
there is no such hosted job.

#### `jobs.service.close_hosted_job`

```python
async def close_hosted_job(session: AsyncSession, job_id: uuid.UUID) -> None:
```

Close a hosted job: it is never recommended again. Closing twice is a no-op.

#### `jobs.service.public_slug`

```python
async def public_slug(session: AsyncSession, job_id: uuid.UUID) -> str:
```

The public page slug of a hosted job (made on first use).

#### `jobs.service.public_slugs`

```python
async def public_slugs(session: AsyncSession, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
```

Existing public slugs of these jobs (none are made).

#### `jobs.service.ingestion_health`

```python
async def ingestion_health(session: AsyncSession) -> dict[str, Any]:
```

Sources by kind and status, the newest run, the failing sources with their error,
and how many jobs are open and were first seen in the last day and week.

### `people.service` (`app/people/service.py`)

#### `people.service.get_profile`

```python
async def get_profile(session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord:
```

The full profile, contact details included, as its owner sees it.

For the person's own screens and for matching on their behalf. Never pass
the result to a company: use :func:`get_profile_for_company`.

Raises ``NotFoundError`` when there is no such profile.

#### `people.service.get_profile_for_user`

```python
async def get_profile_for_user(session: AsyncSession, user_id: uuid.UUID) -> ProfileRecord | None:
```

The profile that belongs to a user, or None when they have not made one.

#### `people.service.get_profile_for_company`

```python
async def get_profile_for_company(
    session: AsyncSession, profile_id: uuid.UUID, organization_id: uuid.UUID
) -> CompanyProfileView | None:
```

The profile as one company may see it, or None when it may not see it.

Returns None when the profile does not exist, is hidden, or has an
employer block on the organization's domain. The view never contains
contact details. This is the only way anything about a candidate reaches
a company.

#### `people.service.list_active_preferences`

```python
async def list_active_preferences(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[PreferenceRecord]:
```

The person's current dealbreakers and preferences (``active`` rows only),
dealbreakers first, then by creation time.

#### `people.service.list_blocked_domains`

```python
async def list_blocked_domains(session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
```

Company domains (lower case) this person has hidden their profile from.

Matching passes them to ``JobSearchFilters.exclude_company_domains``.

#### `people.service.search_profiles`

```python
async def search_profiles(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    query: str | None = None,
    embedding: list[float] | None = None,
    filters: ProfileSearchFilters | None = None,
    limit: int = 50,
) -> list[ProfileSearchHit]:
```

Profiles for a company-side search, best first.

Applies visibility and employer blocks for ``organization_id`` before
anything else, so hidden and blocked profiles are never returned. Pass
``embedding`` (a 768-dimension query vector) or ``query`` (text, embedded
here on the interactive lane); with neither, results are filtered only.

#### `people.service.create_preference`

```python
async def create_preference(
    session: AsyncSession,
    profile_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
```

Add a dealbreaker or preference. A dealbreaker's weight is stored as 1.0.

#### `people.service.replace_preference`

```python
async def replace_preference(
    session: AsyncSession,
    profile_id: uuid.UUID,
    preference_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
```

Change a preference: the old row is closed and its ``superseded_by``
points at the new row, which is returned. Nothing is overwritten.

Raises ``NotFoundError`` when the row is not this profile's and
``ConflictError`` when it is already closed.

#### `people.service.close_preference`

```python
async def close_preference(
    session: AsyncSession, profile_id: uuid.UUID, preference_id: uuid.UUID
) -> PreferenceRecord:
```

Close a preference with no replacement (the person dropped it).

Raises ``NotFoundError`` when the row is not this profile's and
``ConflictError`` when it is already closed.

#### `people.service.set_visibility`

```python
async def set_visibility(
    session: AsyncSession, profile_id: uuid.UUID, visibility: ProfileVisibility
) -> None:
```

Who may see the profile. Raises ``NotFoundError`` when there is no such profile.

#### `people.service.add_block`

```python
async def add_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> list[str]:
```

Hide the profile from a company domain. Returns every blocked domain afterwards.

#### `people.service.remove_block`

```python
async def remove_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> list[str]:
```

Lift a block. Raises ``NotFoundError`` when there was none. Returns the rest.

#### `people.service.get_primary_resume`

```python
async def get_primary_resume(session: AsyncSession, profile_id: uuid.UUID) -> PrimaryResume | None:
```

The person's primary resume (id and extracted text), or None when there is none.

#### `people.service.get_primary_resume_file`

```python
async def get_primary_resume_file(
    session: AsyncSession, profile_id: uuid.UUID
) -> tuple[bytes, str, str] | None:
```

The primary resume's file as ``(bytes, file name, content type)`` (P3-S8), or
None when there is no primary resume or its file is missing.

#### `people.service.get_primary_resume_text`

```python
async def get_primary_resume_text(session: AsyncSession, profile_id: uuid.UUID) -> str | None:
```

The extracted text of the primary resume, or None when there is none or no text.

#### `people.service.page_profile_countries`

```python
async def page_profile_countries(
    session: AsyncSession, *, after: uuid.UUID | None = None, limit: int = 500
) -> list[tuple[uuid.UUID, str | None]]:
```

``(profile id, country)`` pairs in id order, ``limit`` at a time after ``after``.

#### `people.service.profile_ids_for_user`

```python
async def profile_ids_for_user(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
```

The person's profile ids (one today).

#### `people.service.export_for_user`

```python
async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
```

``profile``, ``resumes``, ``preferences`` (closed ones too) and ``employer_blocks``.

#### `people.service.delete_for_user`

```python
async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
```

Delete the profile and everything under it. Returns the resume files and folder.

### `matching.service` (`app/matching/service.py`)

#### `matching.service.run_for_profile`

```python
async def run_for_profile(
    session: AsyncSession, profile_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
```

Run the funnel for one person: find the jobs that fit them.

Stores kept and ruled-out matches (updating existing rows and keeping the
old version in ``match_history``) and one ``match_runs`` row. When nothing
changed since the last run it does no work and returns ``skipped=True``.

Raises ``NotFoundError`` when there is no such profile.

#### `matching.service.run_for_job`

```python
async def run_for_job(
    session: AsyncSession, job_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
```

Run the funnel for one job: find the people who fit it.

The same funnel with the job as the subject and profiles as the
candidates. Only profiles the job's company may see are considered.

Raises ``NotFoundError`` when there is no such job.

#### `matching.service.list_matches`

```python
async def list_matches(
    session: AsyncSession,
    profile_id: uuid.UUID,
    *,
    status: MatchStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MatchRecord]:
```

A person's stored matches, best first. ``status`` narrows to kept or ruled out.

#### `matching.service.start_profile_run`

```python
async def start_profile_run(
    session: AsyncSession,
    profile_id: uuid.UUID,
    trigger: MatchTrigger = MatchTrigger.ON_DEMAND,
    *,
    notify: bool = False,
) -> uuid.UUID:
```

Create a run row and queue the run in the caller's transaction. Returns the run id.

The caller checks the profile exists and belongs to the person. The run
happens when the transaction commits and a worker picks it up. With
``notify``, the person gets an in-app notification with the counts when the
run finishes (L2: the agent says it will tell them, and does).

#### `matching.service.run_outcome`

```python
async def run_outcome(session: AsyncSession, run_id: uuid.UUID) -> RunOutcome | None:
```

A run's state and counts; None when there is no such run.

#### `matching.service.notify_run_done`

```python
async def notify_run_done(session: AsyncSession, run_id: uuid.UUID) -> uuid.UUID | None:
```

Tell the person their match search is done, with the counts. In the caller's
transaction; returns the notification id, or None when the run is not a
finished profile run.

#### `matching.service.get_match`

```python
async def get_match(session: AsyncSession, match_id: uuid.UUID) -> MatchRecord:
```

One stored match. Raises ``NotFoundError`` when there is none.

#### `matching.service.find_match`

```python
async def find_match(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID
) -> MatchRecord | None:
```

The stored match for this person and job, or None.

#### `matching.service.record_feedback`

```python
async def record_feedback(
    session: AsyncSession,
    *,
    match_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: MatchFeedbackAction,
    reason: str | None = None,
) -> uuid.UUID:
```

Save, dismiss, applied or "not for me" on one match. Returns the feedback id.

The caller checks the match belongs to the person. Raises ``NotFoundError``
when there is no such match.

#### `matching.service.feedback_history`

```python
async def feedback_history(
    session: AsyncSession, match_id: uuid.UUID
) -> list[tuple[MatchFeedbackAction, datetime]]:
```

Every feedback action on one match with its time, oldest first.

#### `matching.service.latest_feedback_at`

```python
async def latest_feedback_at(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
```

When the newest feedback on each of these matches was given.

#### `matching.service.latest_feedback`

```python
async def latest_feedback(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, MatchFeedbackAction]:
```

The newest feedback action on each of these matches (matches with none are absent).

#### `matching.service.dismissed_match_ids`

```python
async def dismissed_match_ids(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
```

Those of ``match_ids`` the person ever dismissed or marked "not for me".

#### `matching.service.export_for_user`

```python
async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
```

``matches`` (with reasons and history), ``match_runs`` and ``feedback``.

``feedback`` holds every row on the person's matches and every row they wrote.

#### `matching.service.delete_for_user`

```python
async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
```

Delete the person's matches (history and feedback go with them) and runs.

Feedback the person wrote on someone else's match loses its author.

#### `matching.service.match_ids_for_profiles`

```python
async def match_ids_for_profiles(
    session: AsyncSession, profile_ids: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
```

Every stored match id for these profiles (account deletion cleans references).

### `companies.service` (`app/companies/service.py`)

#### `companies.service.get_organization_domain`

```python
async def get_organization_domain(session: AsyncSession, organization_id: uuid.UUID) -> str | None:
```

The organization's domain, lower case, or None (no domain, or no such organization).

#### `companies.service.organization_for_company`

```python
async def organization_for_company(
    session: AsyncSession, company_id: uuid.UUID
) -> uuid.UUID | None:
```

The organization that claimed this public company, or None when none has.

#### `companies.service.export_for_user`

```python
async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
```

``organizations`` (memberships), ``introductions`` and ``hires`` about the person.

#### `companies.service.delete_for_user`

```python
async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
```

Delete memberships, introductions and hires about the person, and take the
person's matches out of every shortlist. Roles they created stay with the
company and lose their author. Hires survive anonymised (B39).

#### `companies.service.excluded_profile_ids_for_role`

```python
async def excluded_profile_ids_for_role(
    session: AsyncSession, role_id: uuid.UUID
) -> set[uuid.UUID]:
```

People who declined or did not reply to this role and have not asked to be
shown again. The shortlist leaves them out.

#### `companies.service.withdraw_introductions_for_profile`

```python
async def withdraw_introductions_for_profile(session: AsyncSession, profile_id: uuid.UUID) -> int:
```

Withdraw open requests to this person now (call when they hide or block).
The periodic task and every read do it anyway; this makes it immediate.

### `delivery.service` (`app/delivery/service.py`)

#### `delivery.service.export_for_user`

```python
async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
```

``digest_settings``, ``digests``, ``notifications``, ``tailored_resumes``, ``applications``.

#### `delivery.service.delete_for_user`

```python
async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
```

Delete those rows. Returns the tailored-resume PDFs and their folder.

### `agent.service` (`app/agent/service.py`)

#### `agent.service.export_for_user`

```python
async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
```

``conversations``, each with its ``messages`` and ``memory_events``.

#### `agent.service.delete_for_user`

```python
async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
```

Delete the person's conversations; messages and memory events go with them.

## Gateway signatures (`app/llm`)

#### `llm.chat`

```python
async def chat(
    messages: Sequence[Message],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> str:
```

Messages in, text out.

``purpose`` names the call site (``"agent.reply"``); it is stored on the
``llm_calls`` row and is how costs are grouped. ``model`` is a tier
(``"smart"`` or ``"fast"``) or an explicit model name.

Raises ``LlmError`` when the provider fails after the retries.

#### `llm.chat_stream`

```python
async def chat_stream(
    messages: Sequence[Message],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> AsyncIterator[str]:
```

Like :func:`chat`, but yields the text piece by piece as it arrives.

A failure before the first piece is retried; after the first piece it is
raised, because the caller has already shown part of the reply. The
``llm_calls`` row is written when the stream ends, however it ends.

#### `llm.structured`

```python
async def structured[T: BaseModel](
    messages: Sequence[Message],
    schema: type[T],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> T:
```

Messages and a Pydantic model in, a validated instance out.

The provider is asked for JSON that follows the model's schema. The reply
is validated here, including the model's own validators. If it fails, the
model is shown its output and the errors and asked once more (one repair
retry). Both attempts are recorded in the one ``llm_calls`` row.

Raises ``StructuredOutputError`` when the second reply is still invalid,
and ``LlmError`` when the provider fails.

#### `llm.embed`

```python
async def embed(
    texts: Sequence[str],
    kind: EmbedKind | str,
    lane: EmbedLane | str,
    *,
    purpose: str = "embed",
    task: str | None = None,
) -> list[list[float]]:
```

One 768-dimension unit vector per text, in order.

    ``kind`` is ``"document"`` for stored text (jobs, profiles), sent as is,
    or ``"query"`` for a search, sent as ``Instruct: <task>
Query: <text>``
    (decision B27). ``task`` defaults to ``JOB_SEARCH_TASK``; use
    ``PEOPLE_SEARCH_TASK`` to find people. ``lane`` is ``"interactive"`` when a user is waiting or ``"bulk"``
    for ingestion and backfills.

    Raises ``EmbeddingInputError`` when some texts cannot be embedded (empty,
    or rejected by the server); its ``indices`` name them and its ``vectors``
    hold the rest. Raises ``EmbeddingQueueFullError`` when the interactive lane
    is full, and ``EmbeddingError`` when the server fails after the retries.
    

#### `llm.embedding_spec`

```python
def embedding_spec() -> EmbeddingSpec:
```

What to write in the ``embedding_model`` / ``embedding_version`` /
``embedding_dim`` columns beside a vector produced now.

#### `llm.embedding_stats`

```python
def embedding_stats() -> dict[str, dict[str, int | float | str]]:
```

Queue pressure and totals for each lane (queued texts, oldest wait, ...).

#### `llm.resolve_model`

```python
def resolve_model(model: ModelTier | str) -> str:
```

``"smart"`` and ``"fast"`` map to the configured models; anything else is a model name.

Everything `app.llm` exports: `FAKE_EMBEDDING_MODEL`, `JOB_SEARCH_TASK`, `PEOPLE_SEARCH_TASK`, `CostMeter`, `EmbedKind`, `EmbedLane`, `EmbeddingError`, `EmbeddingInputError`, `EmbeddingQueueFullError`, `EmbeddingSpec`, `LlmConfigError`, `LlmError`, `Message`, `ModelTier`, `StructuredOutputError`, `cache`, `chat`, `chat_stream`, `cost_scope`, `embed`, `embedding_spec`, `embedding_stats`, `fake_embedding`, `fake_llm`, `prompts`, `recorded_spend`, `resolve_model`, `structured`, `tagged`.

<!-- generated:end -->

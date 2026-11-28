# Rules for the first Phase 3 sessions (P3-S1, P3-S2, P3-S3, P3-S5)

Phase 3 builds the company side: a company describes a role, gets a short
list of people who fit with the reason for each, asks for an introduction,
the candidate agrees or declines, and a hire is recorded with its fee.

Four backend sessions build at the same time, each in its own subpackage of
`backend/app/companies/`. A fifth session (P2-S9) is finishing the
candidate side and owns `web/` and may touch any backend module for small
fixes. Where your brief and this file disagree, your brief wins.

## Read first, every session

1. `CLAUDE.md`
2. `architect/elip-architec-decision/00-context.md`: the "Company side"
   and "Money" sections are the specification for Phase 3.
3. `architect/elip-architec-decision/01-architecture.md`
4. `architect/elip-architec-decision/02-decisions.md` (all of it; A18, A19,
   B4, B25, B31 to B39 matter most)
5. `backend/app/contracts/README.md`
6. `reports/P2-S8.md` (module boundaries, the export and delete rule, and
   the boundary test you must keep green), `reports/P1-S8.md` (the match
   engine, `run_for_job`, held-back matches), `reports/P1-S3.md` (privacy:
   `get_profile_for_company`, `search_profiles`, employer blocks).
7. `backend/app/companies/models.py`: the tables already exist
   (`organizations`, `org_members`, `roles`, `shortlists`, `introductions`,
   `hires`).

## Paths

| Path | Owner |
|---|---|
| `backend/app/companies/orgs/`, `backend/app/companies/access.py` | P3-S1 |
| `backend/app/companies/roles/` | P3-S2 |
| `backend/app/companies/intros/` | P3-S3 |
| `backend/app/companies/hires/` | P3-S5 |
| `backend/tests/companies/<your subpackage>/` | you |
| `backend/app/companies/api.py`, `tasks.py`, `service.py`, `models.py` | shared: add only the lines that mount your router, import your tasks, re-export your service functions, or add your columns (marked with your step) |
| Everything outside `backend/app/companies/` | not yours. Call other modules through their `service.py`. If one lacks a function you need, list it under "Change requests" and use the smallest workaround |
| `web/` | not yours |

## The access contract (P3-S1 builds the real one)

Every company-side route and service checks membership through
`backend/app/companies/access.py`:

```python
class Membership:            # a small frozen dataclass or pydantic model
    organization_id: UUID
    user_id: UUID
    role: str                # "owner" | "member"
    access: str              # the organization's access: "pending" | "approved"

async def get_membership(session, user_id) -> Membership | None
async def require_member(session, user, organization_id=None) -> Membership
    # 404 when the user is not a member of that organization (or of any, when
    # organization_id is None); 403 with code "organization_pending" when the
    # organization is not approved. Admins pass for any organization.
```

P3-S1 owns this file. The other three sessions need it before P3-S1 is
merged, so each of them creates the same file with a minimal
implementation of exactly this contract. On merge the orchestrator keeps
P3-S1's version. Do not add anything else to it.

## Rules that hold for every company-side feature

- A company never sees a candidate's contact details, email, phone, links,
  resume file or chat. It sees `CompanyProfileView` only, until an
  introduction is `accepted`. Then, and only for that introduction, the
  contact details are readable.
- A hidden profile or a blocked employer is invisible everywhere on the
  company side, including in lists that were built earlier.
- Nobody can pay to appear on a shortlist, and nothing in the ranking may
  depend on payment.
- Every company action that concerns a person writes `audit_log`.
- Each subpackage implements `export_for_user` and `delete_for_user` for
  the tables it writes, wired the way `reports/P2-S8.md` describes.

## Money (A18)

Total OpenAI spend may never pass 50 US dollars; the guard stops at 45.
Build and test on the fake provider (`LLM_PROVIDER=fake`,
`EMBEDDING_PROVIDER=fake`). Real calls only for the measurements your
brief lists, inside your limit, with `--cache` on evals. Check
`make budget` before and after.

## Shared rules

- Migrations: at most ONE file, revision id starting with your step
  (`p3s1_...`), `down_revision` = the current head on `main` when you start
  (`uv run alembic heads`). The orchestrator orders them on merge.
- Routes declare their session as `Depends(get_session, scope="function")`.
- Prompts are versioned files loaded through `app.llm.prompts`.
- `make check` must pass before you report.
- `.env.session` gives you your own database and ports; yours is a copy of
  the real index with real people and matches. Do not seed or drop it.

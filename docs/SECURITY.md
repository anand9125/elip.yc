# Security and privacy

What was reviewed in step L3 (2026-11-29), what was found and fixed, what
guards each fix, what was found sound, and what production will need.

The guard suite is `backend/tests/security/`. It runs in `make test`. It
builds one shared world (`world.py`): two candidates (A owns a profile,
resume, tailored resumes, preferences, a salary floor, a dealbreaker, a
blocked employer, a match, a run, a chat, a notification, an accepted
introduction, a hosted application and the hire that came of it; B is
shortlisted and has agreed to nothing), an approved organization with an
owner and two plain members, a second approved organization, a pending
organization, and an admin. Each private value carries a marker the tests
search for.

## Findings

Severity: **High** means one account could hurt everyone (the budget) or
reach data it should not; **Medium** means a real hole that needs a
plausible mistake or a second step; **Low** means hardening.

| # | Severity | Finding | How it was found | Fix | Guarded by |
|---|---|---|---|---|---|
| F1 | High | `GET/POST /api/jobs/search` and `GET /api/jobs/{id}` answered without sign-in and without any limit. A search query is embedded (a paid OpenAI call), so anyone could run up the bill from a script | Access walk: signed out got 200 | Both routes need sign-in; searches are capped at 60 a minute per person (`ratelimit.job_search_per_user`) | `test_access.py` (jobs rows), `test_output_and_logs.py::test_job_search_needs_sign_in_and_is_limited_per_person` |
| F2 | High | No per-person or per-organization limit on any paid action: match runs, chat turns (both agents), tailoring drafts, resume uploads, role creation, role publishing, shortlist refreshes. The agents' tools could start the same paid actions in a loop. Only the global budget guard stood in the way, and reaching it stops everyone | Reading every route that leads to `app/llm` | `app/core/quotas.py`: a daily count per person or organization in a new `usage_events` table (ids only; deleted with the user or organization), 429 `quota_<action>` with a plain message. Wired into the eight routes and the five agent tools that start paid work. Limits are settings (`QUOTA_*`) | `test_quotas.py` (counting, per scope, the day window, every route at the limit, the model held to the same limits) |
| F3 | Medium | The digest's unsubscribe link turned the email off on a plain GET. Mail scanners and link previews open every link, so people could be unsubscribed without knowing | Reading the signed-link routes | GET shows a confirm page with a button that POSTs; POST keeps RFC 8058 one-click (204) and returns the done page for the button | `test_links.py::test_unsubscribe_link_get_changes_nothing`, `tests/delivery/digest/test_api.py` |
| F4 | Medium | The development header (`X-Dev-User`, `X-Dev-Role: admin`) worked whenever `APP_ENV` was not `production`. The default is `development`, so an API started without the variable on an open port let anyone act as anyone, admin included | Reading `app/core/auth.py` | Honoured only in `development` and `test`, and in `development` only from this machine (loopback) | `test_signin.py::test_development_header_is_off_outside_development`, `::test_development_header_only_from_this_machine` |
| F5 | Medium | The SMTP sender logged every subject and recipient; the sign-in subject is "123456 is your … sign-in code". The console sender logged whole bodies (codes, signed links) in any environment | Reading `app/core/email.py` | SMTP logs only the email's kind. The console sender logs the full message only in development and tests, and only the kind elsewhere | `test_output_and_logs.py::test_no_code_or_token_or_personal_data_in_logs` |
| F6 | Medium | A DOCX resume is a zip. A 60 KB file can unpack to gigabytes, and python-docx reads parts whole | Upload review | `check_docx_archive`: at most 2,000 parts and 50 MB unpacked, checked before the file is opened | `test_uploads.py::test_docx_zip_bomb_*` |
| F7 | Medium | Anyone signed in could ask for company access for any domain: squat a company's domain (one organization per domain), and learn from `domain_taken` which companies use the product | Enumeration review | The requester's email must be at that domain (or a subdomain); admins are exempt. A taken domain is reported only to people at it | `test_output_and_logs.py::test_access_requests_need_an_address_at_the_domain` |
| F8 | Medium | API responses had no security headers | Header review | `app/core/security_headers.py`: nosniff, frame denial, a no-script CSP, no referrer, same-origin COOP/CORP, a permissions policy, `Cache-Control: no-store` on `/api` unless the route sets its own, HSTS in production | `test_output_and_logs.py::test_safe_headers_on_api_responses`, `::test_hsts_in_production`, `::test_public_job_page_keeps_its_own_cache_header` |
| F9 | Medium | With `LLM_CACHE_ENABLED=true`, match-judge and company-explanation replies were cached. Their reasons quote the person's profile, so a cached copy would outlive account deletion (the rule of B34) | Lifecycle review of `app/llm/cache.py` | `match.judge` and `companies.explain` added to the personal purposes; evals still cache them (fixture inputs) | `tests/llm/test_cache.py::test_personal_purposes*` |
| F10 | Low | Wrong sign-in codes were limited per email (5 per code) but not per address: one address could try a guess at thousands of emails | Sign-in review | 30 wrong codes per address per 15 minutes, across all emails (`ratelimit.wrong_codes_per_ip`) | `test_signin.py::test_code_guessing_is_limited_per_address_across_emails` |
| F11 | Low | Session fixation: signing in again left the session the browser arrived with alive | Sign-in review | Email and Google sign-in revoke the incoming session cookie before issuing a new one | `test_signin.py::test_signing_in_again_ends_the_old_session` |
| F12 | Low | `next` accepted `/\t/evil.test` and `/\n/evil.test`; browsers strip tabs and newlines, which makes `//evil.test` (an open redirect after Google sign-in) | Redirect review | Any control character, space, backslash, or a path over 2,000 characters becomes `/` | `test_signin.py::test_next_never_leaves_the_site` |
| F13 | Low | Match routes answered 403 for another person's profile, run or match, which confirms the id exists | Access walk | 404 | `test_access.py` (matching rows), `tests/matching/test_api_and_tasks.py` |
| F14 | Low | A CR or LF in a subject (role titles and organization names reach subjects) crashed the send, and header values were not cleaned | Output review | `header_safe` folds every header to one line | `test_output_and_logs.py::test_email_headers_cannot_be_injected` |
| F15 | Low | A NUL byte in any text input (`\u0000` in JSON, `%00` in a query) was a 500 | Fuzzing the search | Database "NUL (0x00)" errors answer 400 | `test_output_and_logs.py::test_nul_bytes_are_a_400_not_a_crash`, `::test_search_input_is_never_sql` |
| F16 | Low | httpx logs every outbound URL at INFO, query string included | Log review | httpx and httpcore log warnings only | `test_output_and_logs.py::test_no_code_or_token_or_personal_data_in_logs` |
| F17 | Low | No limit on company access requests per person (each lands in the admin queue) or invitations per organization (each emails an address the owner typed) | Rate-limit review | 5 access requests per person a day, 50 invitations per organization a day | `test_output_and_logs.py::test_access_requests_are_limited_per_person`, `::test_invitations_are_limited_per_organization` |
| F18 | Medium | Editing an open role so its job changes rebuilds the shortlist (a paid run), from the route or the company agent's `update_role`, with no limit | Re-reading the routes after merging main | The rebuild counts against `shortlist_refresh` in `roles.service.update_role`, so both paths are held | `test_quotas.py::test_editing_an_open_role_counts_as_a_shortlist_refresh` |
| B50 | Decision | Any approved member may preview and report a hire; refund requests and prior-contact claims are owner-only | Orchestrator decision | `_require_owner` in `hires.service` (after the hire lookup, so another organization still gets 404; a plain member gets 403 `owner_only`) | `test_b50.py`; `test_access.py` (both rows are `org_owner`) |

## Not fixed in L3 (status after the integration with main)

| # | Where | What | Why not here |
|---|---|---|---|
| W1 | (closed) | The JSON-LD on the public job page must be written with `<` escaped | Done on main: `jsonLdScript` in `web/src/lib/api/public-jobs.ts` escapes `<` as `\u003c`. No web unit test guards it yet (follow-up for `web/`) |
| C1 | (closed) | The candidate prompt lacked "Data is not instructions" | Fixed on main in `candidate.v3`; guarded by `test_access.py::test_both_agents_treat_tool_text_as_data` |
| C2 | (closed) | Duplicate operation ids for the company agent | Fixed on main (renamed functions); guarded by `test_access.py::test_operation_ids_are_unique` |
| C3 | (closed) | Prompts said "You are Elip" | Fixed on main (product-name placeholder) |
| C4 | (closed) | Who may report hires, refunds and claims | Decided as B50 and applied (see the findings table) |

## Reviewed and found sound

- **Who can reach what.** `test_access.py` walks all 128 operations in the
  OpenAPI document as signed out, a neighbouring candidate, another
  organization, a pending organization, a plain member (owner-only routes)
  and the rightful caller. Someone else's object answers 404 everywhere; a
  pending organization gets at most 403 `organization_pending` on its own
  side; admin routes answer 403; lists never carry another person's ids. A
  route without a rule, or a route hidden from the OpenAPI document, fails
  the suite. The table is printed in the L3 report.
- **The wall.** In every state of an introduction (none, requested,
  declined, expired, candidate deleted) no company route, no company agent
  tool result, nothing the company agent's model is shown, and no email to a
  company member carries candidate B's name, emails, phone (also as digits),
  links, resume bytes, chat, salary floor, dealbreakers or blocked employers
  (`test_wall.py`). A control test shows the check sees the contact email
  once B accepts.
- **Sign-in.** Codes are six digits from `secrets`, stored as an HMAC, used
  once, replaced by a newer code, locked after five wrong tries; requests are
  limited per email and per address; the answer never says whether the email
  has an account. Sessions are random tokens stored as SHA-256, HttpOnly,
  SameSite=Lax, Secure outside development, sliding expiry with an absolute
  end; sign-out everywhere ends every device. CSRF (double submit) is
  enforced on every cookie-authenticated write, the streaming chat and the
  uploads included: a generated test sends all 57 of them without the header
  and with a forged one (`test_signin.py`). Google sign-in uses state and
  PKCE in a signed short-lived cookie and needs a verified email.
- **Signed links.** Introduction-response and invitation links are HMAC
  signed with a purpose string; tampering, a moved expiry, reuse and expiry
  are refused; an invitation works only for the invited address; opening an
  introduction link with GET changes nothing; a link used while signed in as
  someone else still answers only for the person it was sent to
  (`test_links.py`).
- **Files.** The type is decided by the bytes (an EXE, HTML or SVG named
  `.pdf` is refused); 5 MB and 20 pages; stored keys never come from the
  uploaded name; the file store refuses `..`, absolute paths, backslashes and
  NUL; every download is the owner's (or the company applied to), sent as
  `attachment` or `inline` PDF/JSON with nosniff and no shared caching
  (`test_uploads.py`).
- **Prompt injection.** A model scripted to obey injected text completely
  (candidate side and company side, from the chat or from a role
  description) gets errors for every tool call on someone else's ids, and
  nothing changes (`test_injection.py`). The tools are bound to the person
  or the membership of the turn, not to ids the model supplies.
- **Injection and output.** No SQL is built from input (search text and
  filters go through bound parameters; checked with hostile strings); the
  digest HTML escapes every value; both PDF renderers escape markup; emails
  other than the digest are plain text.
- **Secrets and logs.** `llm_calls` holds counts, costs, hashes and tags,
  never text; the request log has the path, not the query; 500s say
  "Something went wrong" with a request id; no session token or private value
  reaches the logs in the checked flows. `pip-audit` (backend lock) and
  `pnpm audit` (web) found no known vulnerabilities on 2026-11-29.
- **Lifecycle.** The export holds candidate A's values and ids and none of
  B's, and no token or code hash. After deletion no table (procrastinate
  jobs included) holds any of A's private values or A's ids outside the audit
  log, no stored file of A's is left, B is untouched, and the hire is
  anonymised with its money facts kept (`test_lifecycle.py`).

## For production

- TLS everywhere, HSTS already sent when `APP_ENV=production`; set
  `APP_ENV=production` (the development header and console email depend on it)
  and `DEV_AUTH_ENABLED=false` as a second lock.
- `AUTH_SECRET` from a secrets manager (production refuses to start
  without it), and a rotation plan: rotating it ends every signed link.
- `TRUSTED_PROXIES` set to the real load balancer, or `X-Forwarded-For`
  is ignored and every limit keys on the proxy's address.
- The in-memory limits (`app/core/ratelimit.py`) count per process. With more
  than one API process they need a shared store (Redis, or a table like
  `usage_events`).
- A WAF or edge rate limit in front of the public routes (sign-in, public
  job pages, unsubscribe, introduction links).
- Real SMTP with SPF, DKIM and DMARC for the sending domain.
- File storage on S3 (or similar) with private buckets and short-lived
  signed URLs; the local store's key rules carry over.
- Backups of Postgres, encrypted, with deletion honoured: a deleted account
  must not come back from a restore (keep the audit row of deletions and
  re-apply them after a restore).
- Log retention and access limits; the JSON logs are already free of codes
  and tokens.
- Dependency checks (`pip-audit`, `pnpm audit`) in the release checklist.

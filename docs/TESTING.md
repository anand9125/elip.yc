# Testing it yourself: a checklist

Anand, this is for you. Follow it top to bottom and you will have used every
flow of the product, both sides and the admin console. Each step says what
to do and what you should see. If you see something else, that is a bug:
note the step number.

Everything runs on your laptop. Nothing is deployed and no real email is
sent: every email lands in a local inbox.

---

## 1. Setup (three commands)

1. In the repository folder, once: `cp .env.example .env` and put your
   `OPENAI_API_KEY` in `.env`. (No key? Set `LLM_PROVIDER=fake` and
   `EMBEDDING_PROVIDER=fake` instead. Everything works with canned answers
   and costs nothing.)
2. Run:
   ```sh
   make install infra db
   make demo
   make dev
   ```
   **You should see** `make demo` print a table of demo accounts. `make dev`
   prints `api http://localhost:8100  web http://localhost:3100`, then keeps
   running. Leave that terminal open. Ctrl-C stops everything.
3. Open **<http://localhost:3100>** (the app). Emails are written to the
   `make dev` terminal (the `email (console)` lines) unless real email is set
   up in `.env`; see "Reading email" in `docs/LOCAL.md`.
4. If anything fails, run `make doctor`. It names what is wrong and what to
   run.

> The demo world sits in the same database as the job index. If your
> database also holds a big copy of the index, use a separate database for
> the demo: `DB_NAME=elip_demo make db demo` and `DB_NAME=elip_demo make dev`.

### How signing in works (every account)

1. Go to **Sign in**, type the email, click **Email me a code**.
2. Find the newest `email (console)` line in the `make dev` terminal. Its
   text holds a six-digit code. (With real email set up, the code arrives in
   that mailbox instead.)
3. Type the code. You are in. A new email creates a new candidate account.

Use a private window (or a second browser) for each extra account, so you
can be a company and a candidate at the same time.

---

## 2. Who to sign in as (the demo world)

| Sign in as | What you should see |
|---|---|
| `asha@demo.example.com` | Candidate. Matches (kept and set aside, with reasons), a chat with the recruiter, rules in Settings, a morning digest, tailored resumes in every state, one introduction request waiting |
| `ben@demo.example.com` | Candidate who applied to Northwind's hosted Product Designer role (Applications) |
| `chloe@demo.example.com` | Candidate who declined an introduction |
| `dev@demo.example.com` | Candidate who was introduced and hired (paid) |
| `elena@demo.example.com` | Candidate hired, refund window still open |
| `farid@demo.example.com` | Candidate whose introduction request expired |
| `nw.owner@demo.example.com` | Owner of Northwind Labs: open roles Senior Backend Engineer, Full-stack Engineer, Product Designer (with shortlists), Data Engineer (paused), Head of Customer Success (draft), two hires with invoices |
| `nw.member@demo.example.com` | Member of Northwind Labs: shortlists, introductions, an application |
| `bb.owner@demo.example.com` | Bluebird Health, still waiting for approval |
| `admin@demo.example.com` | Admin console (account menu → Admin): Bluebird to approve, hires and invoices, refunds, spend |

Demo matches and chats are prepared text, so browsing the demo world costs
nothing.

---

## 3. The candidate journey (a brand-new person)

Use a new email such as `you+1@example.com`. Have a resume PDF or .docx ready.
The fixtures in `backend/fixtures/resumes/` work, for example
`sneha-kulkarni.pdf`.

1. **Sign in** with the new email. **See:** you land on **Resume**.
2. **Upload a wrong file** (a .txt or an image). **See:** "That file type is
   not supported. Upload a PDF or a Word (.docx) file."
3. **Upload the resume.** **See:** in about 10 seconds, "Check what we
   read" with your jobs, skills and contact details. Fix anything, then
   **Save profile**.
4. **Talk to the recruiter.** Follow the link to Chat (or open **Chat**).
   Say what you want, for example: "Frontend roles in React. Remote from
   India, hybrid in Pune is fine. I will not work on site five days a week.
   Never crypto. At least 18 lakh a year." **See:** each reply starts with a
   note such as *Noted dealbreaker "…"* and a link to change it in Settings.
   The agent repeats back what it understood and asks one question at a time.
5. Say **"Please look for roles now."** **See:** a card "Started a new match
   search". Open **Matches**: in about 30 seconds you get a list labelled
   *Strong fit / Fit / Stretch*, each with a one-line reason.
6. **Open a match.** **See:** *Why it fits* (each point quotes your resume),
   *What might be missing* (quotes the posting), and *Check before you
   apply*.
7. **Open "Set aside".** **See:** jobs grouped by the rule that removed
   them ("Your dealbreaker: crypto", "on site in San Francisco", too senior…).
8. **Change your mind** in Chat: "My plans changed: I'm moving to Bengaluru,
   hybrid there is fine now." Then "Search again." **See:** a note about the
   update. The new list includes Bengaluru hybrid jobs, and jobs on site five
   days a week stay out.
9. **Tailor a resume:** on a match, **Tailor my resume**. **See:** a list of
   edits, each *BEFORE → AFTER* with a reason. Accept some, reject one,
   **Approve**, **Download PDF**. The PDF has only the accepted edits.
10. **Settings:** your rules are listed and can be edited or removed. Block a
    company by domain (e.g. `razorpay.com`). **See:** "razorpay.com and its
    subdomains" listed.
11. **The morning digest.** It goes out at 07:00 in the person's time zone.
    To get it now, in a second terminal run
    `cd backend && uv run python -m app.delivery.digest run <your email> --no-matching`.
    **See:** an email "3 new matches for you today" in the inbox, each match
    with its reason, one thing to check and a link. The link opens that
    match. The bell in the app shows a new notification. (Without
    `--no-matching` it first runs a fresh search, which costs money. The
    automatic 07:00 send is off in development; see section 7.)
12. **Export:** Settings → **Download my data**. **See:** one JSON file with
    everything (profile, rules, matches, chats, digests…).
13. **Delete:** Settings → **Delete my account…**, type your email,
    **Delete everything**. **See:** you are signed out with a "deleted"
    note. Signing in with the same email starts a new, empty account.

## 4. The company journey (a brand-new company)

Use emails on a made-up domain, e.g. `you@acme-test.in`.

1. **Ask for access:** sign in, go to `/company` (or **Hiring? Ask for
   company access** in the side bar). Fill in the company name, domain and a
   note, then **Ask for access**. **See:** "waiting for approval".
2. **Approve it:** as `admin@demo.example.com`, open Admin. Your company is
   under pending. Click **Approve**. A panel says what will happen. Confirm.
   **See:** back as the owner, you land on **Roles**.
3. **Invite a colleague:** Team → invite `colleague@acme-test.in`. **See:**
   an email "Join …" in the inbox. Sign in as the colleague (private window)
   and open the link, then **Join the organization**. Team shows two members.
4. **Add a role by chat:** Chat → describe the role, e.g. "A frontend
   engineer for our learning app." **See:** it asks one follow-up at a time
   (what they own, must-haves, where, pay, level). Then it drafts the role
   and asks before publishing. It publishes only after you say "publish it".
5. **Shortlist:** open the role → **Shortlist**. **See:** within a minute,
   a few people, each with a fit label, *why they fit* (quoting their resume),
   *what to check* (quoting your role) and *why it might appeal* (marked as
   not confirmed interest). **No names, emails or phone numbers.**
6. **Introduction:** on a person, **Ask for an introduction**, add a note,
   send. **See:** "Introduction requested". That person gets an email "…would
   like to meet you" with *Say yes* / *Say no* links. Either link asks them
   to confirm. (To try both sides, ask for an introduction to the candidate
   you created in part 3, before you delete them. They must match the role.)
7. After they say yes: **Introductions** shows their name, email and phone.
   After a no, you see only "declined", never the reason.
8. **An application:** the role page shows a **Public job page** link. Open it
   signed out, click Apply, sign in as a candidate with a resume, tailor and
   approve a resume, apply. **See:** the consent text before the button. As
   the company: the role's **Applications** tab, **Open the application**,
   download the resume.
9. **A hire:** Introductions → **Report a hire** (or Hires). Enter dates and a
   base salary, then **Check the fee**. **See:** "10% of … = …", the due date
   (14 days after the offer) and the refund window (3 months from the start).
   **Confirm the hire.** **See:** an invoice with a PDF.
10. **Pay it:** as admin, mark the invoice paid. **See:** the company's
    balance shows outstanding 0.
11. **Refund:** on the hire, **They left: ask for a refund**, reason
    "resigned", last day today. **See:** "Eligible, waiting for an admin". It
    appears in the admin's refund queue.
12. **After the candidate deletes their account:** the hire shows "Account
    deleted". Fee, invoice and dates stay. No name remains.

## 5. The admin journey

As `admin@demo.example.com` → Admin:

1. **Organizations:** approve Bluebird Health (`bb.owner@…` can now add
   roles), or reject one with a reason.
2. **Hires:** mark an invoice paid with a date, or void one with a reason.
3. **Refunds and prior-contact claims:** decide each one.
4. **Spend:** what the model calls have cost, by purpose.
5. **Ingestion:** job boards and their health.

Every action shows what will happen before it happens.

---

## 6. Things worth trying (they often break products)

1. **Two tabs:** open Matches in two tabs. Dismiss a job in one and reload
   the other. It is gone there too.
2. **The back button** after approving a tailored resume, after accepting an
   introduction, after deleting the account. You should never be able to do
   it twice or see stale data after a reload.
3. **Reload mid-action:** reload while a chat reply is streaming, while
   matches are searching, while a resume is parsing. The work continues and
   the page picks it up.
4. **Phone width:** narrow the window to about 360 px (or use the browser's
   phone view). Every page should fit with no sideways scrolling, and the
   navigation moves to a bottom bar.
5. **A wrong file:** a .txt, a picture, a PDF over 5 MB, an empty PDF. Each
   should be refused in plain words.
6. **A dealbreaker that removes everything:** tell the agent "only jobs in
   Antarctica" and search. You should see an empty list with the reason
   (everything was ruled out by your rules), not a broken page. (Not
   tried in the final gate: it needs a paid search.)
7. **Declining:** decline an introduction. The company must see only
   "declined".
8. **Hiding:** hide your profile (Settings) or block the company that asked
   for an introduction. The open request should be withdrawn.
9. **Deleting:** delete an account with an accepted introduction and a hire.
   The company keeps the hire and invoice, anonymised.
10. **An old code:** request a code, wait 30 seconds (sooner, it says "Wait
    a moment before asking for another"), request a second, then type the
    first. It is refused.
11. **Signed-out pages:** `/`, `/companies`, `/pricing`, `/questions`,
    `/terms`, `/privacy`, a public job page.

## 7. What costs money

Only real OpenAI calls cost money, and only with `LLM_PROVIDER=openai`.
Rough costs measured in the final gate:

| When you click… | Roughly |
|---|---|
| Upload a resume (parsing) | $0.001 |
| One chat message (candidate or company) | $0.003–0.005 |
| A match search (**Find matches again**, "look for roles", a digest without `--no-matching`) | **$0.15–0.25 each** |
| Tailor my resume | $0.01–0.02 |
| A role's shortlist (built when published) | $0.02–0.05 |
| Sign-in, introductions, applications, hires, invoices, admin, demo world | $0 |

- **See the spend:** `make budget` (by session and purpose), or Admin →
  Spend. `make doctor` shows what is left.
- **Hard stop:** the app refuses model calls once the shared ledger reaches
  $45 (`LLM_HARD_BUDGET_USD`).
- **No background spend:** in development `make dev` runs neither the
  morning-digest tick (each due digest would run a paid search) nor the
  job-board refresh. Nothing costs money until you click something. Turn them
  on with `DIGEST_TICK_ENABLED=true` and `JOBS_REFRESH_ENABLED=true` in
  `.env`. `make jobs` shows which are on. Sending one digest by hand (step 3.11)
  still works.
- **To spend nothing:** `LLM_PROVIDER=fake` and `EMBEDDING_PROVIDER=fake` in
  `.env`.

## 8. How to reset

| To reset | Run |
|---|---|
| The demo world | `make demo` (rebuilds it the same every time) or `make demo-reset` (removes it) |
| Your test accounts | delete them in Settings (candidates); companies stay until `make demo-reset` or a fresh database |
| A whole fresh database | `DB_NAME=elip_try2 make db demo`, then `DB_NAME=elip_try2 make dev` |

## 9. Known limits (most important first)

1. **The judge sometimes contradicts itself on free-text rules and remote
   regions.** In the final gate, a "no betting" job (Phantom) was set aside
   in one search and kept in the next. A "remote, US and Canada only" job was
   kept for someone in India and called "India-eligible". Rules stated
   plainly (salary floor, work mode, industry, location) are applied in code
   and held. Free-text ones depend on the model.
2. **The agent's memory can mis-file a rule.** A spoken dealbreaker was once
   dropped as "already implied". That bug is fixed (L6). Check Settings after
   a chat: what is listed there is what the matching uses.
3. **Shortlists are thin.** Candidate supply is the 13 or so index-copy
   accounts plus whoever you create, so a shortlist often has 2–3 people.
4. **No voice notes.** The reference product transcribes voice notes. This
   build does not.
5. **Roles by chat can leave fields empty.** "Remote from India or hybrid in
   Bengaluru" left the role's work mode as "Unknown" on the role page. Check
   the role's Details tab after publishing.
6. **No payments.** Invoices are paid by bank transfer, outside the system.
   An admin marks them paid. Refund decisions do not email the company.
7. **"Within minutes" for shortlists is not measured.** Locally they take
   about 10–60 seconds.
8. **Google sign-in** works only when `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET` are set. Locally, use email codes.
9. **Not deployed.** No monitoring and no real email provider. Production
   is a separate step (A21).

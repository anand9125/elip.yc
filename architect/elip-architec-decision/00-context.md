# Context: what we are building

## The product in one paragraph

An AI recruiter that works both sides of hiring. A job seeker uploads a resume
and talks to an agent about what they want next and what they would never
take. Every morning the product reads a large, changing index of jobs and
sends that person only the few that fit, each with the reason, what was ruled
out and why, and what still needs checking. It rewrites their resume for a
role and shows every edit before anything is sent. A company describes a role
in plain words and gets a short list of people who fit, each with why they fit
and why the role might appeal to them. The two meet only when both say yes.

The reference product is Elip (tryelip.ai, YC W25). We build the same product
end to end, both sides, as a real product and not a demo. Working codename:
`elip-yc`. The public name is a config value so it can change in one place.

## What the reference product does (researched 2026-11-28)

Sources: tryelip.ai, /companies, /pricing, /terms, /privacy, the YC profile,
and their Software Engineer job posting. The logged-in app was not visible, so
the inside of the app is our own design.

### Candidate side

1. Sign in with Google or a one-time code sent by email.
2. Upload a resume. It becomes a structured profile.
3. Talk to the agent about what you want next. It repeats back what it
   understood. It also accepts voice notes, which it transcribes.
4. The loop, in their words:
   - **Learns:** your experience and your next move.
   - **Looks:** new roles each morning with you in mind.
   - **Filters:** sets aside roles that cross a dealbreaker, and shows the
     reason ("fintech", "on site 6 days", "too junior").
   - **Explains:** each match has a label (strong fit, fit, stretch), a
     one-line reason, and what is missing or unverified.
   - **Tailors:** a resume rewritten for the role, every edit shown as
     old line → new line, approved by you before it is sent.
5. A few matches each morning. Some mornings, none.
6. Tell it your plans changed and future matches change.
7. Applying: for a company hiring through the product, it sends the approved
   resume. For a public listing, you apply yourself.
8. Privacy: companies on the platform can see your profile unless you hide
   it. You can hide it from named employers. Contact details are shared only
   after you accept an introduction. Chats are never shown to employers.
   One request deletes all your data.

### Company side

1. Access starts with a call. Then roles are added in a dashboard.
2. Describe the role in your own words or paste a job description. The agent
   asks follow-ups ("What will this person own?").
3. Within minutes: a short list. Each person has a fit label, their relevant
   experience, and why the role might appeal to them.
4. Request an introduction. The agent checks the person's interest. Both
   sides choose to meet.
5. Nobody can pay to appear on a shortlist.

### Money

- Candidates: free.
- Companies: 10% of first-year base salary, only on a hire. Base only; no
  bonus, commission or equity.
- Invoice when the offer is signed, due in 14 days.
- Full refund if the hire resigns or is let go for performance or conduct
  within 3 months of starting, when reported within 14 days.
- No fee for someone the company was already talking to in the 6 months
  before, when shown within 10 business days of the introduction.
- An introduction counts for 12 months.
- The company reports a hire within 30 days, with start date and base salary.

### Market

No country limit is stated anywhere. The company is a US corporation. The
terms have a clause for users outside the US. Their engineering role is in
Gurugram and Bengaluru and describes the users as "students and early-career
people". We build for India plus remote first, with country as a field on
every job and profile so more countries are a data change, not a code change.

## Why we are building it

The builder is applying to Elip's Software Engineer role. That posting lists
the work: LLM agents that use tools and remember context; matching through
retrieval, ranking and personalisation; semantic search over a large, changing
jobs index; evaluating LLM output quality; shipping reliable backend features.
Skills they name: LLMs and agents, Python backends, SQL and APIs, embeddings.
Our stack follows that list.

## Goals

1. **The whole product, both sides, end to end.** Nothing is a mock.
2. **The core first.** Jobs index, profiles, matching and the agent come
   before the landing page and marketing surface.
3. **Fast, through parallel work.** Independent parts are built by separate
   sessions at the same time.
4. **Reliable.** Every step ships with tests and checks the orchestrator can
   run. LLM quality is measured with evals, not judged by eye.
5. **Smooth.** Streaming chat, fast pages, clear empty states, no dead ends.

## What "done" means for the product

- A new person can sign up, upload a resume, talk to the agent, and the next
  morning receive explained matches drawn from real, live jobs.
- They can see what was ruled out and why, change their mind, get a tailored
  resume with a visible diff, approve it and apply.
- A company can add a role by talking, get an explained shortlist in minutes,
  request an introduction, and the candidate can accept or decline.
- A hire can be recorded and the fee, refund window and prior-contact rule
  are tracked correctly.
- It is deployed, monitored, and its match quality has numbers behind it.

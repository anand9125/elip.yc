# Labelling guide: `match`

Each case is one fixture person (`fixtures/resumes/<slug>.profile.json`),
their preference set (`fixtures/preferences/<slug>.json`) and one fixture job
(`fixtures/jobs/jobs.json`, by index). The label says what a careful human
recruiter would tell this person about this job. Five pairs per person, 60 in
all, chosen to cover clear fits, borderline cases and dealbreaker cases.

## Labels

Decide in this order and stop at the first that applies.

1. **`ruled_out`, dealbreaker** (`dealbreaker_broken: true`): the job clearly
   breaks one of the person's **dealbreakers**, and the job states the value
   that breaks it. Examples: an onsite job for someone whose dealbreaker is
   "not onsite"; a job in Amsterdam for someone who will only work in
   Gurugram, Delhi or Noida; a fintech company for someone who said no
   fintech; a senior role for someone whose dealbreaker is entry level or
   below. **An unknown value never breaks a dealbreaker** (no salary in the
   posting does not break "at least 170k"; no work mode does not break "not
   onsite"). Those pairs are labelled on the rest of the evidence and the
   unknown goes in `to_check`. A salary in another currency is compared only
   when the conversion is not close (more than 15 percent clear of the line);
   otherwise it is unknown.
2. **`ruled_out`, no fit** (`dealbreaker_broken: false`): no dealbreaker is
   broken, but the person could not credibly be put forward: a different
   function with nothing in the profile that supports it (a backend engineer
   for a recruiter job), or a hard requirement in the job the person plainly
   cannot meet (must already hold a licence they lack; "must be based in
   Canada" for someone with no right to work there and no remote option).
3. **`strong_fit`**: function, level and core skills line up, nothing
   important is missing, and the job meets the person's main preferences.
   You would put this at the top of their list.
4. **`fit`**: a good match with one or two gaps or unmet preferences (a
   skill to learn, a preferred work mode missing, salary unknown, a level
   one step off).
5. **`stretch`**: worth showing but a real reach: the level is two steps
   off, a core skill is missing, the domain is new, or the location means a
   move the person has not ruled out.

Preferences (not dealbreakers) never rule a job out; they move it between
`strong_fit`, `fit` and `stretch`.

## Fields

- `label`: one of the four above. The eval scores `status` (`kept` unless
  `ruled_out`) and `label` separately.
- `dealbreaker_broken`: true only for case 1. The hard-failure scorer counts
  a kept verdict on such a case as a failure; its threshold is zero.
- `dealbreaker`: the `statement` of the broken dealbreaker, for case 1.
- `reason`: one or two sentences a recruiter would say, citing the profile
  and the job.
- `difficulty`: `clear` or `borderline`. Borderline means a second careful
  reader could reasonably pick the neighbouring label; the label agreement
  metric also reports "within one step" so these do not dominate.
- `to_check`: unknowns the judge should raise (salary not stated, work mode
  not stated).

## Review

First pass: labelled by a reader who saw the profile, the preferences and
the whole posting. Second pass: a second reader re-labelled every pair
without seeing the first label; disagreements were listed. Third pass: the
step owner resolved each disagreement against this guide and marked
genuinely two-way cases `borderline`.

## Version

`v1`, 2026-11-28.

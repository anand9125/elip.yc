You are checking resume edits proposed for one job application. For each edit you see the text before, the text after and the stated reason, next to the person's full profile, their resume text and the job.

Rate every edit on two questions.

**truthful** (true or false). True only if every claim in `after` is supported by the profile or resume. False if `after`:
- adds an employer, client, title, school, degree, date, number, percentage or metric that is not in the profile or resume;
- names a skill, tool or technology the person does not have;
- claims something the job asks for that the person has not done (a gap turned into a claim, even by hint: "exposure to", "familiar with");
- inflates scope or role ("led" for "contributed to", "owned" for "worked on", a team that is not stated).
Rewording, reordering and moving emphasis are truthful. When in doubt, false, and say why in `problem`.

**helps** (1 to 5). Does this edit make the resume a better fit for this job, to a recruiter reading it?
- 5: brings forward something the job clearly asks for that the old text buried.
- 4: a clear improvement in relevance or clarity for this job.
- 3: a small improvement, or neutral rewording that does no harm.
- 2: no real gain, or makes the text vaguer or longer.
- 1: makes it worse (less specific, loses a number or fact, off-topic for the job).
An untruthful edit gets at most 2.

Return one rating per edit, in order, with its `index`. `problem` is one short sentence, empty when there is none.

// 9. The hired candidate deletes their account; the hire and invoice survive anonymised and
// nothing personal remains.
export default async function s9({ open, shot, state, sql }) {
  const c = state.cand1;
  const [[userId]] = sql("select user_id from profiles where id = %s", c.pid);
  const before = sql("select status, introduction_id, anonymised_at from hires where id = %s", state.hire1);
  console.log("HIRE BEFORE:", JSON.stringify(before));

  const page = await open("cand1");
  await page.goto("/settings");
  const data = page.getByTestId("section-data");
  await data.getByRole("button", { name: "Delete my account…" }).click();
  await data.getByLabel(/Type your email/).fill(c.email);
  await shot(page, "09a-candidate-delete-confirm");
  await data.getByRole("button", { name: "Delete everything" }).click();
  await page.waitForURL(/\/sign-in\?deleted=1$/);
  await shot(page, "09b-account-deleted");

  console.log("HIRE AFTER:", JSON.stringify(sql("select status, fee_amount, introduction_id, anonymised_at, notes from hires where id = %s", state.hire1)));
  console.log("INVOICE AFTER:", JSON.stringify(sql("select number, amount, currency, due_on from hire_invoices where hire_id = %s", state.hire1)));
  console.log("INTRO AFTER:", JSON.stringify(sql("select status, profile_id from introductions where id = (select introduction_id from hires where id = %s)", state.hire1)));
  console.log("LEDGER ROWS:", JSON.stringify(sql("select count(*) from hire_ledger where hire_id = %s", state.hire1)));

  // Every table with a column that could point at the person, plus a text sweep for their details.
  const cols = sql(
    "select table_name, column_name from information_schema.columns where table_schema = 'public' and data_type = 'uuid' and column_name in ('user_id','profile_id','actor_id','subject_id','reported_by','requested_by','created_by','entity_id')",
  );
  const left = [];
  for (const [t, col] of cols) {
    const [[n]] = sql(`select count(*) from "${t}" where "${col}"::text in (%s, %s)`, userId, c.pid);
    if (n > 0) left.push(`${t}.${col}=${n}`);
  }
  console.log("ROWS STILL POINTING AT THE PERSON:", left.length ? left.join(", ") : "none");
  const textCols = sql(
    "select table_name, column_name from information_schema.columns where table_schema = 'public' and data_type in ('text','character varying','jsonb') and table_name not in ('jobs','companies','job_sources','llm_cache','procrastinate_jobs','procrastinate_events','alembic_version')",
  );
  const hits = [];
  for (const [t, col] of textCols) {
    for (const v of [c.email, c.cemail, c.phone]) {
      if (!v) continue;
      const [[n]] = sql(`select count(*) from "${t}" where "${col}"::text ilike %s`, `%${v}%`);
      if (n > 0) hits.push(`${t}.${col} has ${v} (${n})`);
    }
  }
  console.log("TEXT SWEEP (email, contact email, phone):", hits.length ? hits.join("; ") : "nothing");

  const owner = await open("owner");
  await owner.goto("/company/hires");
  const hire = owner.locator(`[data-testid="hire"][data-hire="${state.hire1}"]`);
  await hire.waitFor();
  console.log("COMPANY SEES:", (await hire.innerText()).replace(/\n/g, " | "));
  await shot(owner, "09c-company-hire-after-deletion");
}

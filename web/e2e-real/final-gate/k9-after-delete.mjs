// K9. After the candidate deleted their account: the hire and invoice survive anonymised,
// no row points at the person, the company sees "Account deleted".
import { readFileSync } from "node:fs";
import path from "node:path";
export default async function k9({ open, shot, state, sql, SHOTS }) {
  const c = state.cand;
  const userId = JSON.parse(readFileSync(path.join(SHOTS, "c10-export.json"), "utf8")).account.user.id;
  console.log("HIRE AFTER:", JSON.stringify(sql("select status, fee_amount, anonymised_at is not null, notes from hires where id = %s", state.hire1)));
  console.log("INVOICE AFTER:", JSON.stringify(sql("select number, amount, currency, due_on from hire_invoices where hire_id = %s", state.hire1)));
  console.log("APPLICATIONS LEFT:", JSON.stringify(sql("select count(*) from role_applications where profile_id = %s", c.pid)));
  const cols = sql("select table_name, column_name from information_schema.columns where table_schema = 'public' and data_type = 'uuid' and column_name in ('user_id','profile_id','actor_id','subject_id','reported_by','requested_by','created_by','entity_id')");
  const left = [];
  for (const [t, col] of cols) {
    const [[n]] = sql(`select count(*) from "${t}" where "${col}"::text in (%s, %s)`, userId, c.pid);
    if (n > 0) left.push(`${t}.${col}=${n}`);
  }
  console.log("ROWS STILL POINTING AT THE PERSON:", left.length ? left.join(", ") : "none");
  const [[signin]] = sql("select count(*) from users where email = %s", c.email);
  console.log("sign-in email rows left:", signin);

  const owner = await open("owner");
  await owner.goto("/company/hires");
  const hire = owner.locator(`[data-testid="hire"][data-hire="${state.hire1}"]`);
  await hire.waitFor();
  console.log("COMPANY SEES:", (await hire.innerText()).replace(/\n/g, " | "));
  await shot(owner, "k9-company-hire-after-deletion");
  await owner.goto(`${state.role}?tab=applications`);
  await owner.waitForLoadState("networkidle");
  console.log("COMPANY APPLICATIONS TAB:", (await owner.locator("main").innerText()).slice(0, 600).replace(/\n/g, " | "));
}

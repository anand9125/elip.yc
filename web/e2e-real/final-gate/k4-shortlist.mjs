// K4. The shortlist on the role page; print two explanations next to what the profile says
// and the person's private preferences, to check by hand that they are true and private-free.
export default async function s4({ open, shot, state, save, sql }) {
  const page = await open("owner");
  await page.goto(state.role);
  await page.getByRole("tab", { name: "Shortlist" }).click();
  await page.getByTestId("shortlist-card").first().waitFor({ timeout: 60000 });
  await shot(page, "k4-role-shortlist");
  const roleId = state.role.split("/").pop();
  const view = await (await page.request.get(`/api/companies/roles/${roleId}/shortlist`)).json();
  state.shortlist = view.entries.map((e) => e.profile.id);
  save();
  console.log("ENTRIES:", view.entries.length, "new candidate on it:", state.shortlist.includes(state.cand.pid));
  for (const e of view.entries.filter((x) => x.profile.id === state.cand.pid).concat(view.entries.slice(0, 1))) {
    console.log("\n=== profile", e.profile.id);
    console.log("EXPLANATION:", JSON.stringify(e.explanation, null, 1));
    const [row] = sql(
      "select p.headline, p.summary, p.current_title, p.current_company, p.years_experience, p.location, (select string_agg(r.parsed_text, chr(10)) from resumes r where r.profile_id = p.id) from profiles p where p.id = %s",
      e.profile.id,
    );
    console.log("PROFILE:", JSON.stringify(row).slice(0, 3000));
    console.log(
      "PRIVATE PREFS:",
      JSON.stringify(sql("select kind, dimension, operator, statement from preferences where profile_id = %s and closed_at is null and active", e.profile.id)),
    );
    console.log("BLOCKS:", JSON.stringify(sql("select company_domain from employer_blocks where profile_id = %s", e.profile.id)));
  }
  const html = (await page.content()).toLowerCase();
  for (const pid of state.shortlist) {
    const [[name, email, cemail, phone]] = sql(
      "select p.full_name, u.email, p.contact_email, p.phone from profiles p join users u on u.id = p.user_id where p.id = %s",
      pid,
    );
    for (const v of [name, email, cemail, phone]) if (v && html.includes(v.toLowerCase())) console.log("LEAK on shortlist:", v);
  }
  console.log("no-contact check on the shortlist done");
}

// 5. Request an introduction from the shortlist; as that candidate, see the notification and
// the email, and accept; the company now sees contact details (and did not before).
export default async function s5({ open, shot, state, save, sql, signIn, emails, waitEmail }) {
  const pid = state.shortlist[0];
  const [[name, email, cemail, phone]] = sql(
    "select p.full_name, u.email, p.contact_email, p.phone from profiles p join users u on u.id = p.user_id where p.id = %s",
    pid,
  );
  state.cand1 = { pid, name, email, cemail, phone };
  save();
  const leaks = async (page, where) => {
    const html = (await page.content()).toLowerCase();
    const found = [name, email, cemail, phone].filter((v) => v && html.includes(v.toLowerCase()));
    console.log(found.length ? `LEAK on ${where}: ${found}` : `no contact on ${where}`);
  };

  const owner = await open("owner");
  if (process.env.RESUME !== "1") {
  await owner.goto(state.role);
  await owner.getByRole("tab", { name: "Shortlist" }).click();
  const card = owner.locator(`[data-profile="${pid}"]`);
  await card.waitFor();
  await card.getByRole("button", { name: "Ask for an introduction" }).click();
  await card.getByLabel(/A note for them/).fill("Your settlement ledger work is close to what our claims and payouts team needs.");
  await shot(owner, "05a-intro-request-form");
  var before = emails(email).length;
  await card.getByRole("button", { name: "Send the request" }).click();
  await card.getByTestId("intro-state").filter({ hasText: "Introduction requested" }).waitFor();
  await leaks(owner, "the shortlist after the request");
  await owner.goto("/company/introductions");
  await leaks(owner, "company introductions before acceptance");
  await shot(owner, "05b-company-intro-requested");
  }

  const mail = await waitEmail(email, process.env.RESUME === "1" ? 0 : before, (e) => /would like to meet you/i.test(e.subject ?? ""));
  console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text);
  const cand = await open("cand1");
  await signIn(cand, email, "/notifications");
  await cand.getByTestId("notification").first().waitFor();
  await shot(cand, "05c-candidate-notification");
  await cand.goto("/introductions");
  const req = cand.getByTestId("candidate-intro").filter({ hasText: state.org });
  await req.waitFor();
  await shot(cand, "05d-candidate-introduction");
  await req.getByRole("button", { name: /Accept|Yes/ }).first().click();
  const confirm = cand.getByRole("button", { name: /Yes, share/ });
  if (await confirm.count()) await confirm.first().click();
  await cand.waitForTimeout(1500);
  await shot(cand, "05e-candidate-accepted");

  await owner.reload();
  await owner.getByTestId("contact").first().waitFor();
  console.log("CONTACT BOX:", (await owner.getByTestId("contact").first().innerText()).replace(/\n/g, " | "));
  await shot(owner, "05f-company-contact-after-accept");
}

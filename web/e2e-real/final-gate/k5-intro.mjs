// K5. The company asks for an introduction from the shortlist; the candidate gets the email
// in the inbox and accepts from its link; only then does the company see contact details.
export default async function k5({ open, shot, shotMail, state, save, sql, emails, waitEmail }) {
  const pid = state.cand.pid;
  const [[name, email, cemail, phone]] = sql(
    "select p.full_name, u.email, p.contact_email, p.phone from profiles p join users u on u.id = p.user_id where p.id = %s",
    pid,
  );
  Object.assign(state.cand, { name, cemail, phone });
  save();
  const leaks = async (page, where) => {
    const html = (await page.content()).toLowerCase();
    const found = [name, email, cemail, phone].filter((v) => v && html.includes(v.toLowerCase()));
    console.log(found.length ? `LEAK on ${where}: ${found}` : `no contact on ${where}`);
  };
  const owner = await open("owner");
  await owner.goto(state.role);
  await owner.getByRole("tab", { name: "Shortlist" }).click();
  const card = owner.locator(`[data-profile="${pid}"]`);
  await card.waitFor();
  await leaks(owner, "the shortlist before the request");
  await card.getByRole("button", { name: "Ask for an introduction" }).click();
  await card.getByLabel(/A note for them/).fill("Your classroom interface work is close to what our practice screens need.");
  await shot(owner, "k5a-intro-request-form");
  const before = (await emails(email)).length;
  await card.getByRole("button", { name: "Send the request" }).click();
  await card.getByTestId("intro-state").filter({ hasText: "Introduction requested" }).waitFor();
  await owner.goto("/company/introductions");
  await leaks(owner, "company introductions before acceptance");
  await shot(owner, "k5b-company-intro-requested");

  const mail = await waitEmail(email, before, (e) => /would like to meet you/i.test(e.subject ?? ""));
  console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text);
  await shotMail(mail, "k5c-inbox-intro-email");
  const link = mail.text.match(/(https?:\/\/\S+\/introductions\/respond\?token=\S+action=accept)/)[1];
  const cand = await open("cand");
  await cand.goto(new URL(link).pathname + new URL(link).search);
  await cand.getByTestId("candidate-intro").waitFor();
  await shot(cand, "k5d-candidate-opens-email-link");
  await cand.getByRole("button", { name: /Yes, share my details/ }).click();
  await cand.getByTestId("accepted-note").waitFor();
  console.log("ACCEPTED NOTE:", await cand.getByTestId("accepted-note").innerText());
  await shot(cand, "k5e-candidate-accepted");

  await owner.goto("/company/introductions");
  await owner.getByTestId("contact").first().waitFor();
  console.log("CONTACT BOX:", (await owner.getByTestId("contact").first().innerText()).replace(/\n/g, " | "));
  await shot(owner, "k5f-company-contact-after-accept");
  await owner.goto(state.role);
  await owner.getByRole("tab", { name: "Shortlist" }).click();
  await owner.getByTestId("shortlist-card").first().waitFor();
  await leaks(owner, "the shortlist after acceptance");
}

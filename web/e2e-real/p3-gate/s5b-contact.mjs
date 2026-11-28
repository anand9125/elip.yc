// 5b. After acceptance: the company's Introductions page shows the contact details; the shortlist still does not.
export default async function s5b({ open, shot, state }) {
  const owner = await open("owner");
  await owner.goto("/company/introductions");
  await owner.getByTestId("contact").first().waitFor();
  console.log("CONTACT BOX:", (await owner.getByTestId("contact").first().innerText()).replace(/\n/g, " | "));
  await shot(owner, "05f-company-contact-after-accept");
  await owner.goto(state.role);
  await owner.getByRole("tab", { name: "Shortlist" }).click();
  await owner.getByTestId("shortlist-card").first().waitFor();
  const html = (await owner.content()).toLowerCase();
  const c = state.cand1;
  const found = [c.name, c.email, c.cemail, c.phone].filter((v) => v && html.includes(v.toLowerCase()));
  console.log(found.length ? `LEAK on shortlist after acceptance: ${found}` : "shortlist still shows no contact");
}

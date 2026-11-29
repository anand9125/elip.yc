// C9. Settings: preferences as remembered, hide the profile from a named employer.
export default async function c9({ open, shot, sql, state }) {
  const page = await open("cand");
  await page.goto("/settings");
  await page.waitForLoadState("networkidle");
  console.log("SETTINGS:\n" + (await page.locator("main").innerText()).slice(0, 2500));
  await shot(page, "c9a-settings");
  const blocks = page.getByTestId("blocks");
  await blocks.getByLabel("Company domain").fill("razorpay.com");
  await blocks.getByRole("button", { name: "Block" }).click();
  await blocks.getByRole("list", { name: "Blocked companies" }).waitFor();
  console.log("BLOCKED:", await blocks.getByRole("list", { name: "Blocked companies" }).innerText());
  console.log("DB:", JSON.stringify(sql("select company_domain from employer_blocks where profile_id = %s", state.cand.pid)));
  await shot(page, "c9b-settings-blocked-employer");
}

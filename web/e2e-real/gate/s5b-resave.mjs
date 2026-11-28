// After the fixes: save the profile again (names the account), then Settings.
export default async function step_s5b_resave({ page, shot }) {
  await page.goto("/resume");
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByText("Saved", { exact: true }).waitFor();
  await page.goto("/settings");
  await page.waitForLoadState("networkidle");
  console.log("ACCOUNT:", (await page.locator("#account").innerText()).replace(/\n/g, " | "));
  const reloc = page.locator('input[name="relocate"]:checked');
  console.log("relocate checked:", await reloc.count(), await reloc.locator("xpath=..").innerText().catch(() => ""));
  await page.locator("#preferences").scrollIntoViewIfNeeded();
  await shot("05d-settings-after-fixes");
}

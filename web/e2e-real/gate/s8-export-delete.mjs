// Step 8: download my data, then delete the account.
import { readFileSync } from "node:fs";
import path from "node:path";
export default async function step_s8_export_delete({ page, shot, SHOTS }) {
  const email = process.env.GATE_EMAIL;
  await page.goto("/settings");
  const data = page.getByTestId("section-data");
  await data.scrollIntoViewIfNeeded();
  const [download] = await Promise.all([page.waitForEvent("download"), data.getByRole("button", { name: "Download my data" }).click()]);
  const file = path.join(SHOTS, "08-export.json");
  await download.saveAs(file);
  const body = JSON.parse(readFileSync(file, "utf8"));
  console.log("EXPORT keys:", Object.keys(body).join(", "));
  for (const [k, v] of Object.entries(body)) if (Array.isArray(v)) console.log(`  ${k}: ${v.length}`);
  await shot("08a-export-downloaded", { fullPage: false });
  await data.getByRole("button", { name: "Delete my account…" }).click();
  await data.getByLabel(/Type your email/).fill(email);
  await shot("08b-delete-confirm", { fullPage: false });
  await data.getByRole("button", { name: "Delete everything" }).click();
  await page.waitForURL(/\/sign-in\?deleted=1$/);
  await shot("08c-deleted");
  const res = await page.request.get("/api/auth/session");
  console.log("session after delete:", res.status());
}

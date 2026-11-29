// C10. Download my data, then delete the account (checks after deletion: k9-after-delete).
import { readFileSync } from "node:fs";
import path from "node:path";
export default async function c10({ open, shot, state, sql, SHOTS }) {
  const c = state.cand;
  const [[userId]] = sql("select user_id from profiles where id = %s", c.pid);
  const page = await open("cand");
  await page.goto("/settings");
  const data = page.getByTestId("section-data");
  await data.scrollIntoViewIfNeeded();
  const [download] = await Promise.all([page.waitForEvent("download"), data.getByRole("button", { name: "Download my data" }).click()]);
  const file = path.join(SHOTS, "c10-export.json");
  await download.saveAs(file);
  const body = JSON.parse(readFileSync(file, "utf8"));
  console.log("EXPORT keys:", Object.keys(body).join(", "));
  for (const [k, v] of Object.entries(body)) if (Array.isArray(v)) console.log(`  ${k}: ${v.length}`);
  await data.getByRole("button", { name: "Delete my account…" }).click();
  await data.getByLabel(/Type your email/).fill(c.email);
  await shot(page, "c10a-delete-confirm");
  await data.getByRole("button", { name: "Delete everything" }).click();
  await page.waitForURL(/\/sign-in\?deleted=1$/);
  await shot(page, "c10b-deleted");
  console.log("session after delete:", (await page.request.get("/api/auth/session")).status());

}

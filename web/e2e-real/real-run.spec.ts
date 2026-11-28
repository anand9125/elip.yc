import { expect, test } from "@playwright/test";
import { writeFileSync } from "node:fs";
import path from "node:path";

import { codeFromLog } from "./log";

const SHOTS = path.resolve(__dirname, "../test-results/real-run");
const RESUME = path.resolve(__dirname, "../../backend/fixtures/resumes/asha-rao.pdf");
const shot = (page: import("@playwright/test").Page, name: string) =>
  page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });

test("real run: Asha Rao on the real index", async ({ page }) => {
  process.env.E2E_API_LOG = process.env.REAL_API_LOG;
  const email = `asha.real-${Date.now()}@example.com`;
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/sign-in?next=%2Fresume");
  await shot(page, "01-sign-in");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await page.getByLabel("Digit 1 of 6").click();
  await page.keyboard.type(await codeFromLog(email));
  await expect(page).toHaveURL(/\/resume$/);
  await shot(page, "02-resume-empty");

  await page.getByLabel("Choose a resume file").setInputFiles(RESUME);
  await shot(page, "03-resume-parsing");
  await expect(page.getByRole("heading", { name: "Check what we read" })).toBeVisible({ timeout: 180_000 });
  await shot(page, "04-profile-review");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();

  await page.getByText("No, I will not relocate").click();
  await expect(page.locator('input[name="relocate"]:checked')).toHaveCount(1);
  const form = page.getByRole("form", { name: "New rule" });
  const add = page.getByRole("button", { name: "Add a dealbreaker or preference" });

  await add.click();
  await form.getByLabel("Dimension").selectOption("industry");
  await form.getByLabel("Rule").selectOption("not_in");
  await form.getByText("Fintech", { exact: true }).click();
  await form.getByLabel("In your own words").fill("No fintech");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("dealbreaker")).toHaveCount(1);

  await add.click();
  await form.getByLabel("Dimension").selectOption("work_mode");
  await form.getByText("Remote", { exact: true }).click();
  await form.getByText("Hybrid", { exact: true }).click();
  await form.getByLabel("In your own words").fill("Remote or hybrid only");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("dealbreaker")).toHaveCount(2);

  await add.click();
  await form.getByText("Preference: I lean this way").click();
  await form.getByLabel("Dimension").selectOption("role_type");
  await form.getByText("Engineering", { exact: true }).click();
  await form.getByLabel("In your own words").fill("Backend engineering roles");
  await form.getByRole("button", { name: "Add", exact: true }).click();

  await add.click();
  await form.getByText("Preference: I lean this way").click();
  await form.getByLabel("Dimension").selectOption("seniority");
  await form.getByText("Senior", { exact: true }).click();
  await form.getByText("Staff", { exact: true }).click();
  await form.getByLabel("In your own words").fill("Senior or staff level");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("preference")).toHaveCount(2);
  await shot(page, "05-preferences");

  await page.getByRole("link", { name: "Go to matches" }).click();
  await page.getByRole("button", { name: "Find matches" }).click();
  const pressed = Date.now();
  await expect(page.getByTestId("funnel")).toBeVisible();
  await page.waitForTimeout(4000);
  await shot(page, "06-matches-running");
  await expect(page.getByTestId("match-card").first()).toBeVisible({ timeout: 540_000 });
  const firstResultMs = Date.now() - pressed;
  await shot(page, "07-matches");
  const kept = await page.getByRole("list", { name: "Matches" }).innerText();
  await page.getByRole("tab", { name: /Set aside/ }).click();
  await expect(page.getByTestId("set-aside")).toBeVisible();
  await shot(page, "08-set-aside");
  const ruled = await page.getByTestId("set-aside").innerText();
  await page.setViewportSize({ width: 360, height: 740 });
  await shot(page, "09-set-aside-360");
  await page.getByRole("tab", { name: /Matches/ }).click();
  await shot(page, "10-matches-360");
  writeFileSync(path.join(SHOTS, "result.json"), JSON.stringify({ email, firstResultMs, kept, ruled }, null, 2));
});

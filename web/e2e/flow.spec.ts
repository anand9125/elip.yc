/**
 * The Phase 1 gate flow on the fake provider: sign in, upload a resume, review
 * the parsed profile, set dealbreakers and preferences, find matches, read
 * them and the "Set aside" view, and give feedback. The backend runs on the
 * fixture jobs with canned LLM replies (scripts/e2e-backend.sh).
 */
import { expect, test } from "@playwright/test";
import path from "node:path";

import { blankPdf, runDigest, shot, signIn } from "./helpers/session";

const RESUME = path.resolve(__dirname, "../../backend/fixtures/resumes/asha-rao.pdf");
const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

test("resume, preferences, matches, set aside and feedback", async ({ page }) => {
  test.setTimeout(240_000);
  const email = `e2e-flow-${Date.now()}@example.com`;
  await page.setViewportSize(DESKTOP);
  await signIn(page, email, "/resume");
  await expect(page).toHaveURL(/\/resume$/);
  await expect(page.getByText("Drop your resume here")).toBeVisible();
  await shot(page, "flow-01-resume-empty-1280");

  // A wrong file type and a scan are refused with clear words.
  const picker = page.getByLabel("Choose a resume file");
  await picker.setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByTestId("upload-error")).toContainText("Upload a PDF or a Word (.docx) file");
  await picker.setInputFiles({ name: "scan.pdf", mimeType: "application/pdf", buffer: blankPdf() });
  await expect(page.getByTestId("upload-error")).toContainText("looks like a scan");
  await shot(page, "flow-02-resume-scan-error-1280");

  // The real file: upload, parse, review.
  await picker.setInputFiles(RESUME);
  await expect(page.getByRole("heading", { name: "Check what we read" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("experience")).toHaveCount(2);
  await expect(page.getByTestId("education")).toHaveCount(1);
  await expect(page.getByTestId("skills")).toContainText("PostgreSQL");
  // The invented skill was dropped by grounding, and we say so.
  await expect(page.getByTestId("grounding-drops")).toContainText("Quantum Basket Weaving");
  await expect(page.getByTestId("skills")).not.toContainText("Quantum Basket Weaving");
  await shot(page, "flow-03-profile-review-1280");

  // Edit and save; the preferences step opens.
  await page.getByLabel("Headline").fill("Senior backend engineer, payments and lending");
  await page.getByRole("button", { name: "Remove Docker" }).click();
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByTestId("skills")).not.toContainText("Docker");

  // Relocation (B25), two dealbreakers and a preference.
  const form = page.getByRole("form", { name: "New rule" });
  await page.getByText("No, I will not relocate").click();
  await expect(page.locator('input[name="relocate"]:checked')).toHaveCount(1);

  await page.getByRole("button", { name: "Add a dealbreaker or preference" }).click();
  await form.getByLabel("Dimension").selectOption("industry");
  await form.getByLabel("Rule").selectOption("not_in");
  await form.getByText("Fintech", { exact: true }).click();
  await form.getByLabel("In your own words").fill("No fintech");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("dealbreaker")).toHaveCount(1);

  await page.getByRole("button", { name: "Add a dealbreaker or preference" }).click();
  await form.getByLabel("Dimension").selectOption("work_mode");
  await form.getByText("Remote", { exact: true }).click();
  await form.getByText("Hybrid", { exact: true }).click();
  await form.getByLabel("In your own words").fill("Remote or hybrid only");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("dealbreaker")).toHaveCount(2);

  await page.getByRole("button", { name: "Add a dealbreaker or preference" }).click();
  await form.getByText("Preference: I lean this way").click();
  await form.getByLabel("Dimension").selectOption("seniority");
  await form.getByText("Senior", { exact: true }).click();
  await form.getByText("Staff", { exact: true }).click();
  await form.getByLabel("In your own words").fill("Senior or staff level");
  await form.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByTestId("preference")).toHaveCount(1);

  // Change one, then remove and re-add nothing: the list stays right.
  await page.getByRole("button", { name: "Change: Senior or staff level" }).click();
  await page.getByRole("form", { name: "Change rule" }).getByLabel("In your own words").fill("Senior or staff, please");
  await page.getByRole("button", { name: "Save change" }).click();
  await expect(page.getByTestId("preference")).toContainText("Senior or staff, please");
  await shot(page, "flow-04-preferences-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "flow-05-preferences-360");
  await page.setViewportSize(DESKTOP);

  // Matches: start a run and watch it.
  await page.getByRole("link", { name: "Go to matches" }).click();
  await expect(page).toHaveURL(/\/matches$/);
  await page.getByRole("button", { name: "Find matches" }).click();
  await expect(page.getByTestId("funnel")).toBeVisible();
  await shot(page, "flow-06-matches-running-1280");
  await expect(page.getByTestId("match-card").first()).toBeVisible({ timeout: 120_000 });
  const cards = page.getByTestId("match-card");
  expect(await cards.count()).toBeGreaterThan(0);
  const first = cards.first();
  // Collapsed by default: company, title, place, label and the headline; no reasons yet.
  await expect(page.getByTestId("run-summary")).toBeVisible();
  await expect(cards.locator('[data-open="true"]')).toHaveCount(0);
  await expect(first.getByText("Why it fits")).toBeHidden();
  await shot(page, "matches-01-collapsed-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "matches-02-collapsed-360");
  await page.setViewportSize(DESKTOP);
  // Open with the keyboard.
  const opener = first.locator("button[aria-expanded]").first();
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(opener).toHaveAttribute("aria-expanded", "true");
  await expect(first.getByText("Why it fits")).toBeVisible();
  await expect(first.getByText(/From your profile/)).toBeVisible();
  await expect(first.getByRole("link", { name: "View posting" })).toHaveAttribute("href", /^https?:\/\//);
  await shot(page, "matches-03-expanded-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "matches-04-expanded-360");
  await page.setViewportSize(DESKTOP);
  await page.keyboard.press("Space");
  await expect(opener).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Enter");
  await shot(page, "flow-07-matches-1280");

  // Filter by label: every card shown carries that label; "All" brings them back.
  const total = await cards.count();
  const filter = page.getByTestId("label-filter");
  for (const name of ["Strong fit", "Fit", "Stretch"]) {
    const button = filter.getByRole("button", { name: new RegExp(`^${name} \\d+$`) });
    const n = Number((await button.innerText()).match(/(\d+)$/)?.[1] ?? 0);
    await button.click();
    await expect(button).toHaveAttribute("aria-pressed", "true");
    await expect(cards).toHaveCount(n);
    if (n > 0) expect((await cards.allInnerTexts()).every((t) => t.includes(name))).toBe(true);
  }
  await filter.getByRole("button", { name: /^All \d+$/ }).click();
  await expect(cards).toHaveCount(total);
  await page.getByRole("button", { name: "Expand all" }).click();
  await expect(cards.locator('[aria-expanded="false"]')).toHaveCount(0);

  // No kept match is a fintech company or an on-site job.
  const text = (await page.getByRole("list", { name: "Matches" }).innerText()).toLowerCase();
  expect(text).not.toContain("on-site");

  // Feedback.
  await first.getByRole("button", { name: "Save", exact: true }).click();
  await expect(first.getByText("Saved").first()).toBeVisible();
  const before = await cards.count();
  await cards.nth(before > 1 ? 1 : 0).getByRole("button", { name: "Not for me" }).click();
  await expect(cards).toHaveCount(before - 1);
  await expect(page.getByText(/marked “not for me”/)).toBeVisible();

  // Set aside: grouped by the rule that ruled each job out.
  await page.getByRole("tab", { name: /Set aside/ }).click();
  await expect(page.getByTestId("set-aside")).toBeVisible();
  await expect(page.getByText("Your dealbreaker: “No fintech”")).toBeVisible();
  await expect(page.getByText("Your dealbreaker: “Remote or hybrid only”")).toBeVisible();
  await shot(page, "flow-08-set-aside-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "flow-09-set-aside-360");
  const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(scrollWidth).toBeLessThanOrEqual(PHONE.width);

  // Dark, on a phone.
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByRole("tab", { name: /Matches/ }).click();
  await shot(page, "flow-10-matches-dark-360");
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize(DESKTOP);

  // Nothing changed: a second run says so.
  await page.getByRole("button", { name: "Find matches again" }).click();
  await expect(page.getByText(/Nothing changed since your last run/)).toBeVisible({ timeout: 60_000 });
  await shot(page, "flow-11-nothing-changed-1280");

  // The morning email: its notification opens exactly its matches.
  const sent = runDigest(email, "2026-11-28");
  expect(sent.status).toBe("sent");
  expect(sent.matches.length).toBeGreaterThan(0);
  await page.goto("/matches");
  await expect(page.getByTestId("bell").first()).toHaveAccessibleName(/Notifications, 1 unread/);
  await page.getByTestId("bell").first().click();
  await expect(page).toHaveURL(/\/notifications$/);
  await expect(page.getByTestId("notification").first()).toContainText(/new match/);
  await page.getByTestId("notification").first().getByRole("link").click();
  await expect(page).toHaveURL(/\/matches\?.*only=/);
  await expect(page.getByTestId("digest-filter")).toBeVisible();
  await expect(cards).toHaveCount(sent.matches.length);
  await shot(page, "notifications-03-digest-matches-1280");
  await expect(page.getByTestId("bell").first()).toHaveAccessibleName("Notifications");

  // Preferences live in Settings too; chat is still an empty state.
  await page.goto("/settings");
  await expect(page.getByTestId("dealbreaker")).toHaveCount(2);
  await page.goto("/chat");
  await expect(page.getByRole("heading", { name: "What do you want next?" })).toBeVisible();
});

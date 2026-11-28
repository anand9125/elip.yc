/**
 * P2-S5: Settings (morning email, visibility, blocked companies, sessions,
 * export and delete) and in-app notifications, on the fake provider.
 */
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

import { makeProfile, runDigest, shot, signIn } from "./helpers/session";

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

async function sectionShots(page: Page, id: string, name: string) {
  for (const [vp, w] of [
    [DESKTOP, 1280],
    [PHONE, 360],
  ] as const) {
    await page.setViewportSize(vp);
    const section = page.getByTestId(`section-${id}`);
    await section.scrollIntoViewIfNeeded();
    await section.screenshot({ path: `test-results/screenshots/settings-${name}-${w}.png` });
  }
  await page.setViewportSize(DESKTOP);
}

async function noHorizontalScroll(page: Page) {
  await page.setViewportSize(PHONE);
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(PHONE.width);
  await page.setViewportSize(DESKTOP);
}

test("settings: morning email, visibility, blocked companies, export, delete", async ({ page }) => {
  test.setTimeout(180_000);
  const email = `e2e-settings-${Date.now()}@example.com`;
  await page.setViewportSize(DESKTOP);
  await signIn(page, email, "/settings");
  await expect(page).toHaveURL(/\/settings$/);
  // No profile yet: each profile section says what to do first.
  await expect(page.getByTestId("section-visibility")).toContainText("Add your resume first");
  await makeProfile(page, "Settings Person");
  await page.reload();

  // Morning email: on by default; change the hour and zone, then turn it off.
  const digest = page.getByTestId("digest-settings");
  const toggle = digest.getByRole("switch", { name: "Morning email" });
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await digest.getByLabel("Time", { exact: true }).selectOption("8");
  await expect(digest.getByText("Saved")).toBeVisible();
  await digest.getByLabel("Time zone").selectOption("Asia/Kolkata");
  await expect(digest.getByText(/Next email:/)).toBeVisible();
  await sectionShots(page, "digest", "01-digest");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await expect(digest.getByText("Off: no morning email.")).toBeVisible();
  // It was stored: a reload shows the same.
  await page.reload();
  await expect(page.getByRole("switch", { name: "Morning email" })).toHaveAttribute("aria-checked", "false");
  await expect(page.getByTestId("digest-settings").getByLabel("Time", { exact: true })).toHaveValue("8");
  await expect(page.getByTestId("digest-settings").getByLabel("Time zone")).toHaveValue("Asia/Kolkata");
  await page.getByRole("switch", { name: "Morning email" }).click();
  await expect(page.getByRole("switch", { name: "Morning email" })).toHaveAttribute("aria-checked", "true");

  // Visibility, in plain words.
  const vis = page.getByTestId("visibility");
  await expect(vis.getByLabel(/Visible to companies/)).toBeChecked();
  await vis.getByText("Hidden", { exact: true }).click();
  await expect(vis.getByLabel(/Hidden/)).toBeChecked();
  await expect(vis.getByText("No company can find or see your profile.", { exact: false })).toBeVisible();
  await sectionShots(page, "visibility", "02-visibility");

  // Blocked companies: add by domain, list, remove; a bad domain is refused.
  const blocks = page.getByTestId("blocks");
  await expect(blocks.getByText("No companies blocked.")).toBeVisible();
  await blocks.getByLabel("Company domain").fill("not a domain");
  await blocks.getByRole("button", { name: "Block" }).click();
  await expect(blocks.getByRole("alert")).toContainText("like acme.com");
  await blocks.getByLabel("Company domain").fill("https://www.Acme.com/careers");
  await blocks.getByRole("button", { name: "Block" }).click();
  await expect(blocks.getByTestId("blocked-domain")).toHaveCount(1);
  await expect(blocks.getByTestId("blocked-domain")).toContainText("acme.com");
  await blocks.getByLabel("Company domain").fill("globex.com");
  await blocks.getByLabel("Company domain").press("Enter");
  await expect(blocks.getByTestId("blocked-domain")).toHaveCount(2);
  await sectionShots(page, "blocks", "03-blocks");
  await blocks.getByRole("button", { name: "Unblock globex.com" }).click();
  await expect(blocks.getByTestId("blocked-domain")).toHaveCount(1);
  await page.reload();
  await expect(page.getByTestId("blocked-domain")).toHaveCount(1);
  await expect(page.getByTestId("visibility").getByLabel(/Hidden/)).toBeChecked();

  await sectionShots(page, "preferences", "04-preferences");
  await sectionShots(page, "sessions", "05-sessions");
  await noHorizontalScroll(page);

  // Export: one JSON file with every category.
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download my data" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^my-data-\d{4}-\d{2}-\d{2}\.json$/);
  const data = JSON.parse(readFileSync(await download.path(), "utf8")) as Record<string, unknown>;
  for (const key of [
    "account",
    "profile",
    "resumes",
    "preferences",
    "matches",
    "feedback",
    "conversations",
    "digests",
    "notifications",
    "tailored_resumes",
  ]) {
    expect(data, key).toHaveProperty(key);
  }
  expect((data.account as { user: { email: string } }).user.email).toBe(email);
  expect(data.employer_blocks).toEqual([expect.objectContaining({ company_domain: "acme.com" })]);

  // Delete: needs the typed email.
  const dataSection = page.getByTestId("section-data");
  await dataSection.getByRole("button", { name: "Delete my account…" }).click();
  const confirm = dataSection.getByLabel(/Type your email/);
  await expect(confirm).toBeFocused();
  await confirm.fill("someone@example.com");
  await expect(dataSection.getByRole("button", { name: "Delete everything" })).toBeDisabled();
  await confirm.fill(email);
  await sectionShots(page, "data", "06-data-delete");
  await dataSection.getByRole("button", { name: "Delete everything" }).click();
  await expect(page).toHaveURL(/\/sign-in\?deleted=1$/);
  await expect(page.getByTestId("account-deleted")).toBeVisible();
  await shot(page, "settings-07-deleted-1280");
  expect((await page.request.get("/api/me")).status()).toBe(401);

  // Signing in again with the same email is a fresh, empty account.
  await signIn(page, email, "/settings");
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByTestId("section-visibility")).toContainText("Add your resume first");
  await expect(page.getByTestId("section-blocks")).toContainText("Add your resume first");
});

test("sign out everywhere ends the session", async ({ page }) => {
  const email = `e2e-signout-${Date.now()}@example.com`;
  await signIn(page, email, "/settings");
  await expect(page).toHaveURL(/\/settings$/);
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await expect(page).toHaveURL(/\/sign-in/);
  expect((await page.request.get("/api/me")).status()).toBe(401);
});

test("notifications: bell count, list, no matches today, mark as read", async ({ page }) => {
  const email = `e2e-notify-${Date.now()}@example.com`;
  await page.setViewportSize(DESKTOP);
  await signIn(page, email, "/notifications");
  await expect(page).toHaveURL(/\/notifications$/);
  await expect(page.getByRole("heading", { name: "No notifications yet" })).toBeVisible();
  await expect(page.getByTestId("unread-count")).toHaveCount(0);

  await makeProfile(page, "Notify Person");
  const out = runDigest(email, "2026-11-27");
  expect(out.status).toBe("empty");
  runDigest(email, "2026-11-28");

  await page.reload();
  const bell = page.getByTestId("bell").first();
  await expect(bell).toHaveAccessibleName("Notifications, 2 unread");
  const items = page.getByTestId("notification");
  await expect(items).toHaveCount(2);
  await expect(items.first()).toContainText("No matches today");
  await expect(items.first()).toContainText("found nothing new");
  await shot(page, "notifications-01-list-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "notifications-02-list-360");
  await expect(page.getByTestId("bell").last()).toBeVisible(); // the phone header's bell
  await page.setViewportSize(DESKTOP);

  await items.first().getByRole("button", { name: /Mark as read/ }).click();
  await expect(bell).toHaveAccessibleName("Notifications, 1 unread");
  await page.getByRole("button", { name: "Mark all as read" }).click();
  await expect(bell).toHaveAccessibleName("Notifications");
  await expect(page.getByText("All read.")).toBeVisible();
  await page.reload();
  await expect(page.getByText("All read.")).toBeVisible();
});

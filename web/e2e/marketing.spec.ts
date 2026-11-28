import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

import { signIn } from "./helpers/session";

/** L5: the public pages. Signed out, light and dark, 360 and 1280 px. */
const SHOTS = path.resolve(__dirname, "../test-results/marketing");

const PAGES = [
  { slug: "home", path: "/", h1: "Only the jobs worth your morning." },
  { slug: "companies", path: "/companies", h1: "A short list, with the reasons." },
  { slug: "pricing", path: "/pricing", h1: "Free to look. 10% on a hire." },
  { slug: "questions", path: "/questions", h1: "Straight answers." },
  { slug: "terms", path: "/terms", h1: "Terms of use" },
  { slug: "privacy", path: "/privacy", h1: "Privacy" },
];

function watchConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}

async function noSidewaysScroll(page: Page) {
  const [scroll, client] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  expect(scroll, "no horizontal scroll").toBeLessThanOrEqual(client);
}

for (const p of PAGES) {
  test(`${p.slug}: renders in light and dark, 360 and 1280 px, no console errors`, async ({ page }) => {
    const errors = watchConsole(page);
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      for (const width of [1280, 360]) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(p.path);
        await expect(page.getByRole("heading", { level: 1 })).toHaveText(p.h1);
        await expect(page.locator("html")).toHaveClass(scheme === "dark" ? /dark/ : /^(?!.*dark)/);
        await noSidewaysScroll(page);
        await page.screenshot({ path: path.join(SHOTS, `${p.slug}-${width}-${scheme}.png`), fullPage: true });
      }
    }
    // Metadata and the plain-text version come from the same content.
    await expect(page).toHaveTitle(/Kith/);
    expect(await page.locator('meta[name="description"]').getAttribute("content")).toBeTruthy();
    expect(await page.locator('meta[property="og:image"]').getAttribute("content")).toContain("opengraph-image");
    const text = await page.request.get(`/text/${p.slug}`);
    expect(text.status()).toBe(200);
    expect(text.headers()["content-type"]).toContain("text/plain");
    expect(await text.text()).toContain(p.h1);
    expect(errors).toEqual([]);
  });
}

test("legal pages are marked as drafts", async ({ page }) => {
  for (const p of ["/terms", "/privacy"]) {
    await page.goto(p);
    await expect(page.getByTestId("draft-notice")).toHaveText(/Draft for legal review/);
  }
});

test("home: the main action leads to sign-in, then to the resume page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("preview-match")).toBeVisible();
  await expect(page.getByTestId("preview-set-aside")).toBeVisible();
  await expect(page.getByTestId("preview-diff")).toBeVisible();
  await page.getByTestId("primary-action").first().click();
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fresume$/);
});

test("companies: ask for access leads into the real access request", async ({ page }) => {
  await page.goto("/companies");
  await page.getByTestId("primary-action").first().click();
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fcompany$/);
  await signIn(page, `l5-${Date.now()}@example.com`, "/company");
  await expect(page).toHaveURL(/\/company$/);
  await expect(page.getByRole("button", { name: "Ask for access" })).toBeVisible();
});

test("pricing states the backend's terms; the index lists every page", async ({ page }) => {
  await page.goto("/pricing");
  for (const t of ["10% of the first-year base salary", "Due 14 days after the offer was signed", "within 3 months of starting", "within 14 days of their leaving", "6 months before the introduction", "10 business days", "12 months"]) {
    await expect(page.getByText(t, { exact: false }).first()).toBeVisible();
  }
  const index = await (await page.request.get("/llms.txt")).text();
  for (const p of PAGES) expect(index).toContain(`/text/${p.slug}`);
});

test("signed-in people at / still go to the app, and the header is keyboard-usable", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await signIn(page, `l5-home-${Date.now()}@example.com`, "/");
  // Sign-in returns to "/", which for a signed-in person is the app, not the home page.
  await expect(page).toHaveURL(/\/(resume|chat)$/);
  await expect(page.getByTestId("primary-action")).toHaveCount(0);
});

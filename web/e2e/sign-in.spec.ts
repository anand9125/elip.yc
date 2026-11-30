import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

const API_LOG = path.resolve(__dirname, ".logs/api.log");
const SHOTS = path.resolve(__dirname, "../test-results/screenshots");

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

/** The newest sign-in code emailed to `email`, read from the API's JSON log. */
async function codeFromLog(email: string): Promise<string> {
  for (let i = 0; i < 50; i++) {
    if (existsSync(API_LOG)) {
      const lines = readFileSync(API_LOG, "utf8").split("\n").reverse();
      for (const line of lines) {
        if (!line.startsWith("{")) continue;
        const entry = JSON.parse(line) as { message?: string; to?: string; text?: string };
        if (entry.message === "email (console)" && entry.to === email) {
          const match = entry.text?.match(/\b(\d{6})\b/);
          if (match?.[1]) return match[1];
        }
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`no sign-in code for ${email} in ${API_LOG}`);
}

async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
}

async function typeCode(page: Page, code: string) {
  const first = page.getByLabel("Digit 1 of 6");
  await first.click();
  await page.keyboard.type(code);
}

test("a signed-out request to a protected API route gets 401", async ({ request }) => {
  const me = await request.get("/api/me");
  expect(me.status()).toBe(401);
  expect((await me.json()).error.code).toBe("unauthorized");
});

test("sign in with an emailed code, use the shell, sign out", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;

  // A signed-out visit to a protected page goes to sign-in, remembering the page.
  await page.setViewportSize(DESKTOP);
  await page.goto("/matches");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fmatches$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await shot(page, "01-sign-in-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "02-sign-in-360");
  await page.setViewportSize(DESKTOP);

  // Request a code.
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Resend code in \d+s/ })).toBeDisabled();
  const code = await codeFromLog(email);

  // A wrong code is refused with a clear message.
  const wrong = code
    .split("")
    .map((d) => String((Number(d) + 1) % 10))
    .join("");
  await typeCode(page, wrong);
  await expect(page.locator("#sign-in-error")).toContainText("4 tries left");
  await shot(page, "03-code-wrong-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "04-code-wrong-360");
  await page.setViewportSize(DESKTOP);

  // The right code signs in and returns to the page that was asked for.
  await typeCode(page, code);
  await expect(page).toHaveURL(/\/matches$/);
  await expect(page.getByRole("heading", { level: 1, name: "Matches" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Add your resume first" })).toBeVisible();
  await shot(page, "05-shell-matches-1280");

  // Every route, through the navigation.
  const nav = page.getByRole("navigation", { name: "Main" }).first();
  for (const [label, empty, file] of [
    ["Chat", "What do you want next?", "06-shell-chat-1280"],
    ["Resume", null, "07-shell-resume-1280"],
    ["Settings", null, "08-shell-settings-1280"],
  ] as const) {
    await nav.getByRole("link", { name: label }).click();
    await expect(page).toHaveURL(new RegExp(`/${label.toLowerCase()}$`));
    await expect(page.getByRole("heading", { level: 1, name: label })).toBeVisible();
    await expect(nav.getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
    if (empty) await expect(page.getByRole("heading", { name: empty })).toBeVisible();
    await shot(page, file);
  }
  await expect(page.getByText(email).first()).toBeVisible();

  // Dark theme, chosen in settings.
  await page.getByText("Dark", { exact: true }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  // Matches is no longer in the navigation (Picks replaced it); the page itself remains.
  await page.goto("/matches");
  await expect(page.getByRole("heading", { level: 1, name: "Matches" })).toBeVisible();
  await shot(page, "09-shell-matches-dark-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "10-shell-matches-dark-360");
  await page.goto("/settings");
  await page.getByText("Light", { exact: true }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);

  // Phone layout: top bar and bottom tab bar.
  await page.goto("/chat");
  const tabBar = page.getByRole("navigation", { name: "Main" });
  await expect(tabBar).toBeVisible();
  await expect(page.locator("aside.bg-sidebar")).toBeHidden(); // the desktop sidebar
  await shot(page, "11-shell-chat-360");
  await tabBar.getByRole("link", { name: "Resume" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Resume" })).toBeVisible();
  const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(scrollWidth).toBeLessThanOrEqual(PHONE.width);

  // Keyboard: the account menu opens, Escape closes it and focus returns.
  const accountButton = page.getByRole("button", { name: `Account menu for ${email}` }).last();
  await accountButton.focus();
  await page.keyboard.press("Enter");
  const menu = page.getByRole("menu", { name: "Account" });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem").first()).toBeFocused();
  await shot(page, "12-account-menu-360");
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(accountButton).toBeFocused();

  // An unknown page.
  await page.setViewportSize(DESKTOP);
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
  await shot(page, "13-not-found-1280");

  // Sign out from the account menu.
  await page.goto("/settings");
  await page.getByRole("button", { name: `Account menu for ${email}` }).first().click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);

  // Signed out for real: protected pages and the API refuse.
  await page.goto("/chat");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fchat$/);
  const me = await page.request.get("/api/me");
  expect(me.status()).toBe(401);
});

test("an expired session cookie goes to sign-in and comes back after", async ({ page, context, baseURL }) => {
  // A cookie the API does not know passes the optimistic check, then the layout sends it on.
  await context.addCookies([
    { name: "elip_session", value: "not-a-real-session", url: baseURL! },
  ]);
  await page.goto("/resume");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fresume$/);

  const email = `e2e-return-${Date.now()}@example.com`;
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await typeCode(page, await codeFromLog(email));
  await expect(page).toHaveURL(/\/resume$/);
  await expect(page.getByRole("heading", { level: 1, name: "Resume" })).toBeVisible();
});

/**
 * P3-S7: the company side, on the fake provider. Request access, approval by
 * an admin (through the API), team and profile, a role written in free text,
 * edited and published, its shortlist, an introduction request, the
 * candidate's answer through the email link, and contact details appearing
 * for the company then and only then.
 *
 * Screenshots of every screen at 360 and 1280 px: test-results/p3-company/.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

import { adminDecide, closeHostedRoles, linkFromLog, myOrganizationId, signIn, whoIs } from "./helpers/session";

const DIR = path.resolve(__dirname, "../test-results/p3-company");
mkdirSync(DIR, { recursive: true });
const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

/** Both widths, full page; also checks the phone layout has no sideways scroll. */
async function shots(page: Page, name: string) {
  await page.setViewportSize(PHONE);
  await page.waitForTimeout(150);
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width, `${name} scrolls sideways at 360 px`).toBeLessThanOrEqual(PHONE.width);
  await page.screenshot({ path: path.join(DIR, `${name}-360.png`), fullPage: true });
  await page.setViewportSize(DESKTOP);
  await page.waitForTimeout(150);
  await page.screenshot({ path: path.join(DIR, `${name}-1280.png`), fullPage: true });
}

async function darkShot(page: Page, name: string) {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload();
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: path.join(DIR, `${name}-dark-1280.png`), fullPage: true });
  await page.setViewportSize(PHONE);
  await page.screenshot({ path: path.join(DIR, `${name}-dark-360.png`), fullPage: true });
  await page.setViewportSize(DESKTOP);
  await page.emulateMedia({ colorScheme: "light" });
  await page.reload();
}

// A published role is a hosted job; never leave one open for the candidate specs that run after this one.
test.beforeAll(closeHostedRoles);
test.afterAll(closeHostedRoles);

type Person = { email: string; name: string; contact_email: string | null; phone: string | null };

/** The acceptance check: nothing on this company page names or reaches the person. */
async function noContact(page: Page, person: Person, where: string) {
  await page.waitForLoadState("networkidle");
  const text = (await page.locator("body").innerText()).toLowerCase();
  const html = (await page.content()).toLowerCase();
  for (const value of [person.name, person.email, person.contact_email, person.phone]) {
    if (!value) continue;
    expect(text.includes(value.toLowerCase()), `${where} shows "${value}" before acceptance`).toBe(false);
    expect(html.includes(value.toLowerCase()), `${where} has "${value}" in its HTML before acceptance`).toBe(false);
  }
  const digits = person.phone?.replace(/\D/g, "");
  if (digits) expect(text.replace(/\D/g, "").includes(digits), `${where} shows the phone number`).toBe(false);
}

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: DESKTOP });
  return context.newPage();
}

test("company side: access, team, role, shortlist, introduction, contact details only after yes", async ({ page, browser }) => {
  test.setTimeout(300_000);
  const stamp = Date.now();
  const domain = `co${stamp}.com`;
  const orgName = `Northstar ${stamp}`;
  const hm = `hm@${domain}`;
  await page.setViewportSize(DESKTOP);

  // --- 1. Not a member: a quiet entry, no company navigation -----------------------
  await signIn(page, hm, "/notifications");
  await expect(page).toHaveURL(/\/notifications$/);
  await expect(page.getByTestId("hiring-link").first()).toBeVisible();
  await expect(page.getByTestId("side-switch")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Roles" })).toHaveCount(0);
  await shots(page, "01-candidate-with-hiring-link");

  // --- 2. Ask for access -------------------------------------------------------------
  await page.getByTestId("hiring-link").first().click();
  await expect(page).toHaveURL(/\/company$/);
  const form = page.getByTestId("access-form");
  await shots(page, "02-access-request-form");
  await form.getByRole("button", { name: "Ask for access" }).click();
  await expect(form.getByRole("alert")).toContainText("company name");
  await form.getByLabel("Company name").fill(orgName);
  await form.getByLabel("Website domain").fill(domain);
  await form.getByLabel(/A note for us/).fill("We hire about ten engineers a year.");
  await form.getByRole("button", { name: "Ask for access" }).click();
  const pending = page.getByTestId("access-pending");
  await expect(pending).toContainText("opening access to a few companies at a time");
  await expect(pending).toContainText(orgName);
  // A member now: the switch appears, but no company navigation while pending.
  await expect(page.getByTestId("side-switch").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Roles", exact: true })).toHaveCount(0);
  await shots(page, "03-access-pending");
  // Company pages send a pending member back to the explanation.
  await page.goto("/company/roles");
  await expect(page).toHaveURL(/\/company$/);

  // --- 3. A rejected request, for its screen -----------------------------------------
  const other = await newPage(browser);
  const rejDomain = `rej${stamp}.com`;
  await signIn(other, `owner@${rejDomain}`, "/company");
  await other.getByTestId("access-form").getByLabel("Company name").fill(`Rejected ${stamp}`);
  await other.getByTestId("access-form").getByLabel("Website domain").fill(rejDomain);
  await other.getByRole("button", { name: "Ask for access" }).click();
  await expect(other.getByTestId("access-pending")).toBeVisible();
  await adminDecide(other, await myOrganizationId(other), "reject", "We could not confirm that this company is hiring yet.");
  await other.reload();
  await expect(other.getByTestId("access-rejected")).toBeVisible();
  await expect(other.getByTestId("reject-reason")).toContainText("could not confirm");
  await shots(other, "04-access-rejected");
  await other.context().close();

  // --- 4. Approved: into the company area ---------------------------------------------
  const orgId = await myOrganizationId(page);
  await adminDecide(page, orgId, "approve");
  await page.goto("/company");
  await expect(page).toHaveURL(/\/company\/roles$/);
  const nav = page.getByRole("navigation", { name: "Main" }).first();
  for (const item of ["Roles", "Introductions", "Team", "Company"]) await expect(nav.getByRole("link", { name: item })).toBeVisible();
  await expect(page.getByTestId("roles-empty")).toBeVisible();
  await shots(page, "05-roles-empty");
  // The switch goes back to the job search side and its own navigation.
  await page.getByTestId("side-switch").first().getByRole("link", { name: "Looking for a job" }).click();
  await expect(page).toHaveURL(/\/chat/);
  await expect(page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Matches" })).toBeVisible();
  await shots(page, "06-switch-candidate-side");
  await page.goto("/company/roles");

  // --- 5. Company profile ---------------------------------------------------------------
  await nav.getByRole("link", { name: "Company" }).click();
  const profile = page.getByTestId("org-profile");
  await profile.getByLabel("About the company").fill("We build routing software for city logistics. Forty people, mostly engineers.");
  await profile.getByRole("button", { name: "Save" }).click();
  await expect(profile.getByText("Saved")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("org-profile").getByLabel("About the company")).toHaveValue(/routing software/);
  await shots(page, "07-company-profile");

  // --- 6. Team: invite, the last-owner rule, accept the invitation ------------------
  await nav.getByRole("link", { name: "Team" }).click();
  const me = page.getByTestId("member").filter({ hasText: hm });
  await expect(me.getByRole("button", { name: "Leave" })).toBeDisabled();
  await expect(me.getByLabel(/Role for/)).toBeDisabled();
  await expect(me.getByTestId("member-rule")).toContainText("only owner");
  const invite = page.getByTestId("invite");
  await invite.getByLabel("Invite a colleague by email").fill("someone@elsewhere.com");
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await expect(invite.getByRole("alert")).toContainText("your company's domain");
  const colleague = `colleague@${domain}`;
  await invite.getByLabel("Invite a colleague by email").fill(colleague);
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await expect(invite.getByText(`Invitation sent to ${colleague}`)).toBeVisible();
  await expect(page.getByTestId("invitations")).toContainText(colleague);
  await shots(page, "08-team-invite");

  const token = await linkFromLog(colleague, /\/companies\/join\?token=([^\s&"]+)/);
  const col = await newPage(browser);
  await signIn(col, colleague, `/companies/join?token=${token}`);
  await expect(col).toHaveURL(/\/company\/join\?token=/);
  await expect(col.getByTestId("join")).toContainText("Join your team");
  await shots(col, "09-join-invitation");
  await col.getByRole("button", { name: "Join the organization" }).click();
  await expect(col).toHaveURL(/\/company\/roles$/);
  await col.context().close();

  await page.reload();
  await expect(page.getByTestId("member")).toHaveCount(2);
  const colRow = page.getByTestId("member").filter({ hasText: colleague });
  await colRow.getByLabel(/Role for/).selectOption("owner");
  await expect(page.getByTestId("member").filter({ hasText: hm }).getByRole("button", { name: "Leave" })).toBeEnabled();
  await page.getByTestId("member").filter({ hasText: colleague }).getByLabel(/Role for/).selectOption("member");
  await expect(page.getByTestId("member").filter({ hasText: hm }).getByRole("button", { name: "Leave" })).toBeDisabled();
  await shots(page, "10-team-members");

  // --- 7. A role from free text, edited, published ---------------------------------
  await nav.getByRole("link", { name: "Roles" }).click();
  await page.getByRole("link", { name: "New role" }).first().click();
  await shots(page, "11-role-new");
  await page
    .getByLabel(/Describe the role in your own words/)
    .fill(
      "We are hiring a senior backend engineer in Bengaluru, hybrid, to own our payments and ledger APIs. " +
        "Python and PostgreSQL. Budget 40 to 55 lakh a year.",
    );
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/company\/roles\/[0-9a-f-]+$/);
  const fields = page.getByTestId("role-fields");
  await expect(fields).toBeVisible();
  await expect(page.getByTestId("role-status")).toHaveText("Draft");
  // What the product could not find says so.
  await expect(fields.getByTestId("unknown").first()).toBeVisible();
  await shots(page, "12-role-fields-extracted");
  await fields.getByLabel("Title").fill("Senior Backend Engineer");
  await fields.getByLabel("Seniority").selectOption("senior");
  await fields.getByLabel("Work mode").selectOption("hybrid");
  await fields.getByLabel(/Locations/).fill("Bengaluru");
  await fields.getByLabel(/Countries/).fill("in");
  await fields.getByLabel("Pay currency").selectOption("INR");
  await fields.getByLabel(/Pay from/).fill("4000000");
  await fields.getByLabel(/Pay up to/).fill("5500000");
  await fields.getByLabel(/Skills/).fill("Python, PostgreSQL");
  await fields.getByRole("button", { name: "Save details" }).click();
  await expect(fields.getByText("Saved")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("role-title")).toHaveText("Senior Backend Engineer");
  await expect(page.getByText("INR 4,000,000 – 5,500,000")).toBeVisible();

  // Publish: what it does is said first.
  await page.getByTestId("role-actions").getByRole("button", { name: "Publish…" }).click();
  await expect(page.getByTestId("action-confirm")).toContainText("Nobody is contacted until you ask for an introduction");
  await shots(page, "13-role-publish-confirm");
  await page.getByRole("button", { name: "Publish role" }).click();
  await expect(page.getByTestId("role-status")).toHaveText("Open");

  // --- 8. Shortlist ----------------------------------------------------------------
  await page.getByRole("tab", { name: "Shortlist" }).click();
  const cards = page.getByTestId("shortlist-card");
  await expect(cards.first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("shortlist-status")).toContainText(/people|person/);
  const first = cards.first();
  await expect(first.getByTestId("fit-label")).toBeVisible();
  await expect(first.getByTestId("why-fit")).toBeVisible();
  await expect(first.getByTestId("intro-state")).toHaveText("No introduction requested");
  const profileId = (await first.getAttribute("data-profile")) as string;
  const person = whoIs(profileId);
  const roleUrl = page.url();
  await noContact(page, person, "the shortlist");
  await shots(page, "14-shortlist");

  await first.getByRole("button", { name: "Interested" }).click();
  await expect(first.getByRole("button", { name: "Interested" })).toHaveAttribute("aria-pressed", "true");
  // Refresh, and wait until a finished shortlist comes back (it polls while building).
  const rebuilt = page.waitForResponse(
    async (r) => r.url().includes("/shortlist") && r.request().method() === "GET" && (await r.json()).status === "done",
    { timeout: 60_000 },
  );
  await page.waitForTimeout(100);
  await page.getByRole("button", { name: "Refresh" }).click();
  await rebuilt;
  await expect(page.getByTestId("shortlist-status")).not.toContainText("Building");
  await expect(page.getByTestId("shortlist-card").first()).toBeVisible();
  const card = page.locator(`[data-profile="${profileId}"]`);
  await expect(card.getByRole("button", { name: "Interested" })).toHaveAttribute("aria-pressed", "true");

  // --- 9. Ask for an introduction -------------------------------------------------
  await card.getByRole("button", { name: "Ask for an introduction" }).click();
  await expect(card.getByTestId("intro-form")).toContainText("You get their name and contact details only if they say yes");
  await card.getByLabel(/A note for them/).fill("Your ledger work is exactly what we need.");
  await shots(page, "15-intro-request-form");
  await card.getByRole("button", { name: "Send the request" }).click();
  await expect(card.getByTestId("intro-state")).toHaveText("Introduction requested");
  await noContact(page, person, "the shortlist after the request");
  await page.reload();
  await expect(page.locator(`[data-profile="${profileId}"]`).getByTestId("intro-state")).toHaveText("Introduction requested");
  await darkShot(page, "16-shortlist-requested");

  await page.getByRole("tab", { name: "Details" }).click();
  await noContact(page, person, "the role details");
  for (const [link, where] of [
    ["Introductions", "company introductions"],
    ["Team", "team"],
    ["Company", "company profile"],
    ["Roles", "roles list"],
  ] as const) {
    await nav.getByRole("link", { name: link }).click();
    await noContact(page, person, where);
  }
  await nav.getByRole("link", { name: "Introductions" }).click();
  const companyIntro = page.getByTestId("company-intro").first();
  await expect(companyIntro.getByTestId("intro-state")).toHaveText("Introduction requested");
  await expect(page.getByTestId("contact")).toHaveCount(0);
  await shots(page, "17-company-intros-requested");

  // --- 10. The candidate: notification, Introductions, the email link -------------
  const cand = await newPage(browser);
  await signIn(cand, person.email, "/notifications");
  const note = cand.getByTestId("notification").filter({ hasText: `${orgName} would like to meet you` });
  await expect(note).toBeVisible();
  await shots(cand, "18-candidate-notification");
  await note.getByRole("link").click();
  await expect(cand).toHaveURL(/\/introductions$/);
  const req = cand.getByTestId("candidate-intro").filter({ hasText: orgName });
  await expect(req).toContainText("Senior Backend Engineer");
  await expect(req).toContainText("Why you were picked");
  await expect(req.getByTestId("intro-note")).toContainText("ledger work");
  await expect(req).toContainText("we share your name, email and phone");
  await shots(cand, "19-candidate-introductions");
  await cand.context().close();

  // The email's link, not signed in: it shows the request and waits for a click.
  const respondToken = await linkFromLog(person.email, /\/introductions\/respond\?token=([^\s&"]+)&action=accept/);
  const link = await newPage(browser);
  await link.goto(`/introductions/respond?token=${respondToken}&action=accept`);
  await expect(link).toHaveURL(/\/introductions\/respond/);
  const confirm = link.getByTestId("confirm-accept");
  await expect(confirm).toContainText(`Share your name, email and phone with ${orgName}`);
  await shots(link, "20-respond-link-confirm");
  // Opening the link accepted nothing.
  await page.reload();
  await expect(page.getByTestId("company-intro").first().getByTestId("intro-state")).toHaveText("Introduction requested");
  await noContact(page, person, "company introductions after the link was opened");
  await link.getByRole("button", { name: "Yes, share my details" }).click();
  await expect(link.getByTestId("candidate-intro-state")).toHaveText("You said yes");
  await shots(link, "21-respond-link-accepted");
  await link.context().close();

  // --- 11. Contact details: on the company's Introductions page, only now -------
  await page.reload();
  const contact = page.getByTestId("contact");
  await expect(contact).toHaveCount(1);
  await expect(contact).toContainText(person.name);
  if (person.contact_email ?? person.email) await expect(contact).toContainText((person.contact_email ?? person.email) as string);
  if (person.phone) await expect(contact).toContainText(person.phone);
  await expect(page.getByTestId("company-intro").first().getByTestId("intro-state")).toHaveText("Accepted");
  await shots(page, "22-company-intros-accepted");
  await darkShot(page, "22-company-intros-accepted");

  // The shortlist says accepted, and still shows no contact details.
  await page.goto(roleUrl);
  await page.getByRole("tab", { name: "Shortlist" }).click();
  const after = page.locator(`[data-profile="${profileId}"]`);
  await expect(after.getByTestId("intro-state")).toHaveText("Accepted");
  await noContact(page, person, "the shortlist after acceptance");
  await shots(page, "23-shortlist-accepted");

  // Pause, then close: each explained first.
  await page.getByTestId("role-actions").getByRole("button", { name: "Pause…" }).click();
  await expect(page.getByTestId("action-confirm")).toContainText("You can reopen it later");
  await page.getByRole("button", { name: "Pause role" }).click();
  await expect(page.getByTestId("role-status")).toHaveText("Paused");
  await page.getByTestId("role-actions").getByRole("button", { name: "Close…" }).click();
  await expect(page.getByTestId("action-confirm")).toContainText("cannot be reopened");
  await shots(page, "24-role-close-confirm");
  await page.getByRole("button", { name: "Close role" }).click();
  await expect(page.getByTestId("role-status")).toHaveText("Closed");
  await nav.getByRole("link", { name: "Roles" }).click();
  await expect(page.getByTestId("role-row")).toHaveCount(1);
  await shots(page, "25-roles-list");
});

test("candidate side: empty introductions, and a bad email link", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await signIn(page, `e2e-intro-empty-${Date.now()}@example.com`, "/introductions");
  await expect(page.getByTestId("candidate-intros-empty")).toContainText("unless you say yes");
  await shots(page, "26-candidate-introductions-empty");
  await page.goto("/introductions/respond?token=nonsense&action=accept");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/not valid|Bad link/);
  await shots(page, "27-respond-link-invalid");
});

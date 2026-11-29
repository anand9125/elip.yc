/**
 * P3-S8: the company side, second pass, on the fake provider.
 *
 * 1. Admin console: a pending organization approved, another rejected with a reason.
 * 2. Company chat: the hiring-manager agent interviews, repeats the role back,
 *    publishes when told, reads the shortlist and asks for an introduction;
 *    each result is a card that links to the real screen.
 * 3. The public job page signed out (structured data in the page), apply
 *    through sign-in and back; the company opens the application and downloads
 *    the resume; a status is set.
 * 4. A hire on that application: the fee before confirming, the invoice and its
 *    PDF; the admin marks it paid; a refund refused by the rules and one eligible.
 * 5. No company page shows a candidate's name or contact details before
 *    acceptance or application; the closed public page.
 *
 * Screenshots at 360 and 1280 px: test-results/p3-gate-e2e/.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

import { closeHostedRoles, setRole, signIn, whoIs } from "./helpers/session";

const DIR = path.resolve(__dirname, "../test-results/p3-gate-e2e");
mkdirSync(DIR, { recursive: true });
const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };
const RESUME = path.resolve(__dirname, "../../backend/fixtures/resumes/priya-nair.pdf");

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
  await page.waitForTimeout(150);
  await page.screenshot({ path: path.join(DIR, `${name}-dark-1280.png`), fullPage: true });
  await page.emulateMedia({ colorScheme: "light" });
}

type Person = { email: string; name: string; contact_email: string | null; phone: string | null };

async function noContact(page: Page, person: Person, where: string) {
  await page.waitForLoadState("networkidle");
  const text = (await page.locator("body").innerText()).toLowerCase();
  const html = (await page.content()).toLowerCase();
  for (const value of [person.name, person.email, person.contact_email, person.phone]) {
    if (!value) continue;
    expect(text.includes(value.toLowerCase()), `${where} shows "${value}"`).toBe(false);
    expect(html.includes(value.toLowerCase()), `${where} has "${value}" in its HTML`).toBe(false);
  }
}

async function newPage(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: DESKTOP });
  return context.newPage();
}

/** A calendar day as the product shows it (lib/format.ts), in the e2e locale (en-US). */
function dayText(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y as number, (m as number) - 1, d)).toLocaleDateString("en-US", { dateStyle: "medium", timeZone: "UTC" });
}

function isoDay(offset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

async function askAccess(page: Page, name: string, domain: string) {
  const form = page.getByTestId("access-form");
  await form.getByLabel("Company name").fill(name);
  await form.getByLabel("Website domain").fill(domain);
  await form.getByRole("button", { name: "Ask for access" }).click();
  await expect(page.getByTestId("access-pending")).toBeVisible();
}

async function say(page: Page, text: string) {
  const before = await page.getByTestId("assistant-message").count();
  await page.getByLabel("Message your hiring assistant").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
  const reply = page.getByTestId("assistant-message").nth(before);
  await expect(reply).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  return reply;
}

test.beforeAll(closeHostedRoles);
test.afterAll(closeHostedRoles);

test("company gate: admin console, company chat, public page, application, hire and fee", async ({ page, browser }) => {
  test.setTimeout(420_000);
  const stamp = Date.now();
  const domain = `gate${stamp}.com`;
  const orgName = `Kaveri ${stamp}`;
  const owner = `owner@${domain}`;
  await page.setViewportSize(DESKTOP);

  // --- 1. Two organizations ask for access ----------------------------------------
  await signIn(page, owner, "/company");
  await askAccess(page, orgName, domain);
  const other = await newPage(browser);
  const otherName = `Shady ${stamp}`;
  await signIn(other, `x@shady${stamp}.com`, "/company");
  await askAccess(other, otherName, `shady${stamp}.com`);

  // --- 2. The admin console ---------------------------------------------------------
  const adminEmail = `admin${stamp}@example.com`;
  const admin = await newPage(browser);
  await signIn(admin, adminEmail, "/notifications");
  await expect(admin).toHaveURL(/\/notifications$/);
  setRole(adminEmail, "admin");
  await admin.goto("/admin");
  await expect(admin.getByTestId("admin-orgs")).toBeVisible();
  const row = admin.getByTestId("admin-org").filter({ hasText: orgName });
  await expect(row).toBeVisible();
  await expect(admin.getByTestId("admin-spend")).toContainText("limit");
  await expect(admin.getByTestId("admin-ingestion")).toContainText("open jobs");
  await shots(admin, "01-admin-pending");
  await row.getByTestId("approve").click();
  await expect(row.getByTestId("confirm-panel")).toContainText("gets access at once");
  await shots(admin, "02-admin-approve-confirm");
  await row.getByTestId("confirm-go").click();
  await expect(admin.getByTestId("admin-org").filter({ hasText: orgName })).toHaveCount(0);
  const shady = admin.getByTestId("admin-org").filter({ hasText: otherName });
  await shady.getByTestId("reject").click();
  await expect(shady.getByTestId("confirm-go")).toBeDisabled(); // a reason is required
  await shady.getByLabel(/Reason/).fill("We could not confirm the company.");
  await shady.getByTestId("confirm-go").click();
  await expect(admin.getByTestId("admin-org").filter({ hasText: otherName })).toHaveCount(0);
  await other.reload();
  await expect(other.getByTestId("reject-reason")).toContainText("could not confirm");
  await other.context().close();
  // A non-admin gets the not-found page at /admin, and the API refuses them.
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
  await expect(page.getByTestId("admin-orgs")).toHaveCount(0);
  expect((await page.request.get("/api/admin/spend")).status()).toBe(403);

  // --- 3. Company chat ----------------------------------------------------------------
  await page.goto("/company/chat");
  await expect(page.getByTestId("chat-first-time")).toContainText("Who are you hiring?");
  await shots(page, "03-company-chat-empty");
  const q1 = await say(page, "I need to hire a senior backend engineer.");
  await expect(q1).toContainText("own");
  await expect(page).toHaveURL(/\/company\/chat\/[0-9a-f-]+$/);
  await say(page, "They will own our claims and payouts backend: the ledger APIs and the event pipeline.");
  await say(page, "Strong Python and PostgreSQL, and they must have run Kafka in production.");
  await say(page, "Hybrid, three days a week in our Bengaluru office.");
  const draft = await say(page, "Senior. Base pay is 40 to 55 lakh INR a year.");
  await expect(draft.getByTestId("role-card")).toContainText("Senior Backend Engineer");
  await expect(draft.getByTestId("role-card")).toContainText("Draft");
  await expect(draft).toContainText("Shall I publish it");
  await shots(page, "04-company-chat-draft");
  const published = await say(page, "Looks good, publish it.");
  await expect(published.getByTestId("role-card")).toContainText("Open");
  const roleHref = (await published.getByTestId("role-card").getAttribute("href")) as string;
  expect(roleHref).toMatch(/^\/company\/roles\/[0-9a-f-]+$/);

  // Wait for the shortlist to be built before asking the agent about it.
  const roleId = roleHref.split("/").pop() as string;
  await expect
    .poll(async () => ((await (await page.request.get(`/api/companies/roles/${roleId}/shortlist`)).json()) as { status: string }).status, {
      timeout: 60_000,
    })
    .toBe("done");
  const list = await say(page, "Show me the shortlist.");
  await expect(list.getByTestId("shortlist-card")).toBeVisible();
  const shortlist = (await (await page.request.get(`/api/companies/roles/${roleId}/shortlist`)).json()) as {
    entries: Array<{ profile: { id: string } }>;
  };
  const introduced = whoIs(shortlist.entries[0]!.profile.id);
  await noContact(page, introduced, "the company chat with the shortlist");
  const asked = await say(page, "Please ask the first person for an introduction.");
  await expect(asked.getByTestId("intro-card")).toContainText("Introduction requested");
  await noContact(page, introduced, "the company chat after the request");
  await shots(page, "05-company-chat-intro");
  await darkShot(page, "05-company-chat-intro");
  await asked.getByTestId("intro-card").click();
  await expect(page).toHaveURL(/\/company\/introductions$/);
  await noContact(page, introduced, "company introductions before acceptance");

  // The role page: the company explanation on the cards, and the public page link.
  await page.goto(roleHref);
  await page.getByRole("tab", { name: "Shortlist" }).click();
  const card = page.getByTestId("shortlist-card").first();
  await expect(card.getByTestId("card-reason")).toBeVisible();
  await expect(card).not.toContainText(/you said/i);
  await noContact(page, introduced, "the shortlist");
  const publicLink = page.getByTestId("public-page-link").getByRole("link");
  const publicPath = new URL((await publicLink.getAttribute("href")) as string, "http://x").pathname;
  expect(publicPath).toMatch(/^\/jobs\/[a-z0-9-]+$/);
  await shots(page, "06-role-shortlist-explained");

  // --- 4. A second candidate applies from the public page ------------------------
  const applicantEmail = `applicant${stamp}@example.com`;
  const applicant = await newPage(browser);
  // Their resume first (signed in), then sign out to see the page as anyone would.
  await signIn(applicant, applicantEmail, "/resume");
  await applicant.getByLabel("Choose a resume file").setInputFiles(RESUME);
  await expect(applicant.getByRole("heading", { name: "Check what we read" })).toBeVisible({ timeout: 60_000 });
  await applicant.getByRole("button", { name: "Save profile" }).click();
  await expect(applicant.getByText("Saved", { exact: true })).toBeVisible();
  // Signed out, as anyone would see it.
  const visitor = await newPage(browser);
  await visitor.goto(publicPath);
  const job = visitor.getByTestId("public-job");
  await expect(job).toContainText("Senior Backend Engineer");
  await expect(job).toContainText(orgName);
  const ld = JSON.parse((await visitor.locator('script[type="application/ld+json"]').textContent()) as string) as Record<string, unknown>;
  expect(ld["@type"]).toBe("JobPosting");
  expect(ld.title).toBe("Senior Backend Engineer");
  await shots(visitor, "07-public-job");
  // "Apply" goes through sign-in, which comes back to the apply page (`next`).
  await visitor.getByTestId("public-apply").first().click();
  await expect(visitor).toHaveURL(/\/sign-in\?next=/);
  const next = new URL(visitor.url()).searchParams.get("next") as string;
  expect(next).toBe(`${publicPath}/apply`);
  await visitor.context().close();
  await applicant.goto(next);
  await expect(applicant).toHaveURL(new RegExp(`${publicPath}/apply$`));
  const panel = applicant.getByTestId("apply-panel");
  await expect(panel.getByTestId("consent-text")).toContainText(`${orgName} receives the resume you choose`);
  await shots(applicant, "08-apply-consent");
  await panel.getByTestId("apply-submit").click();
  await expect(applicant.getByTestId("applied")).toBeVisible();
  await applicant.goto("/applications");
  await expect(applicant.getByTestId("my-application").first()).toContainText(orgName);
  await expect(applicant.getByTestId("my-application-status").first()).toHaveText("Sent, not opened yet");
  await expect(applicant.getByRole("button", { name: "Withdraw" })).toBeVisible();
  await shots(applicant, "09-my-applications");

  // --- 5. The company opens it, downloads the resume, sets a status ---------------
  await page.goto(`${roleHref}?tab=applications`);
  const app = page.getByTestId("application").first();
  await expect(app).toBeVisible();
  await expect(app.getByTestId("applied-directly")).toBeVisible();
  await shots(page, "10-applications-list");
  await app.getByRole("button", { name: "Open the application" }).click();
  await expect(app.getByTestId("application-contact")).toBeVisible();
  const download = page.waitForEvent("download");
  await app.getByTestId("download-resume").click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.pdf$/);
  await app.getByRole("button", { name: "Interview" }).click();
  await expect(app.getByTestId("status-confirm")).toContainText("They are told you want to interview them");
  await app.getByTestId("status-confirm").getByRole("button", { name: /Set to Interview/ }).click();
  await expect(app.getByTestId("review-status")).toHaveText("Interview");
  await shots(page, "11-application-opened");
  await applicant.reload();
  await expect(applicant.getByTestId("my-application-status").first()).toHaveText("They want to interview you");
  await expect(applicant.getByRole("button", { name: "Withdraw" })).toHaveCount(0);

  // --- 6. Report the hire: the fee first, then the invoice ---------------------------
  await app.getByTestId("report-hire-link").click();
  await expect(page).toHaveURL(/\/company\/hires\?introduction=/);
  await expect(page.getByTestId("terms")).toContainText("How the fee works");
  const form = page.getByTestId("report-hire");
  // An offer signed before the introduction carries no fee, and the preview says why.
  await form.getByLabel("Offer signed on").fill(isoDay(-20));
  await form.getByLabel("Start date").fill(isoDay(-10));
  await form.getByLabel("First-year base salary").fill("1850000");
  await form.getByTestId("check-fee").click();
  await expect(page.getByTestId("fee-amount")).toHaveText("No fee is due for this hire");
  await expect(page.getByTestId("fee-preview")).toContainText(/The offer was signed on .*, before the introduction on .*, so this introduction does not carry a fee./);
  await expect(page.getByTestId("confirm-hire")).toHaveText("Record the hire");
  await form.getByLabel("Offer signed on").fill(isoDay(0));
  await form.getByLabel("Start date").fill(isoDay(0));
  await form.getByLabel("First-year base salary").fill("1850000");
  await form.getByLabel("Currency").fill("INR");
  await form.getByTestId("check-fee").click();
  const preview = page.getByTestId("fee-preview");
  await expect(preview.getByTestId("fee-amount")).toHaveText("Fee: INR 185,000");
  await expect(preview).toContainText("10% of the first-year base salary of INR 1,850,000 = INR 185,000.");
  await expect(preview).toContainText(`Due ${dayText(isoDay(14))}: 14 days after the offer was signed.`);
  await shots(page, "12-hire-fee-preview");
  await page.getByTestId("confirm-hire").click();
  const hire = page.getByTestId("hire").first();
  await expect(hire.getByTestId("hire-status")).toHaveText("Invoiced");
  await expect(hire.getByTestId("invoice-due")).toHaveText(`due ${dayText(isoDay(14))}`);
  const pdfHref = (await hire.getByTestId("invoice-pdf").getAttribute("href")) as string;
  const pdf = await page.request.get(pdfHref);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toContain("application/pdf");
  await expect(page.getByTestId("outstanding")).toContainText("INR 185,000");
  await shots(page, "13-hire-invoiced");

  // --- 7. The admin marks it paid --------------------------------------------------
  await admin.reload();
  const adminHire = admin.getByTestId("admin-hire").filter({ hasText: orgName }).first();
  await adminHire.getByTestId("mark-paid").click();
  await expect(adminHire.getByTestId("confirm-panel")).toContainText("INR 185,000");
  await adminHire.getByTestId("confirm-go").click();
  await expect(admin.getByTestId("admin-hire").filter({ hasText: orgName }).first().getByTestId("admin-hire-status")).toHaveText("Paid");
  await shots(admin, "14-admin-paid");

  // --- 8. Refunds: one the rules refuse, one that is eligible ---------------------
  await page.reload();
  const paid = page.getByTestId("hire").first();
  await expect(paid.getByTestId("hire-status")).toHaveText("Paid");
  await paid.getByTestId("refund-open").click();
  const rf = paid.getByTestId("refund-form");
  await rf.getByLabel("Why they left").selectOption("laid_off");
  await rf.getByLabel("Their last day").fill(isoDay(0));
  await rf.getByTestId("refund-send").click();
  await expect(paid.getByTestId("refund").filter({ hasText: "Refused" })).toBeVisible();
  await expect(paid.getByTestId("refund-refusal")).toContainText("not covered");
  await paid.getByTestId("refund-open").click();
  await paid.getByTestId("refund-form").getByLabel("Why they left").selectOption("resigned");
  await paid.getByTestId("refund-form").getByLabel("Their last day").fill(isoDay(0));
  await paid.getByTestId("refund-form").getByTestId("refund-send").click();
  await expect(paid.locator('[data-testid="refund"][data-status="pending"]')).toContainText("Eligible");
  await shots(page, "15-refunds");

  // --- 9. Closing the role closes its public page -------------------------------
  await page.goto(roleHref);
  await page.getByTestId("role-actions").getByRole("button", { name: "Close…" }).click();
  await page.getByRole("button", { name: "Close role" }).click();
  await expect(page.getByTestId("role-status")).toHaveText("Closed");
  const anon = await newPage(browser);
  await anon.goto(publicPath);
  await expect(anon.getByTestId("job-closed")).toBeVisible();
  await shots(anon, "16-public-job-closed");
  await anon.context().close();
  await applicant.context().close();
  await admin.context().close();
});

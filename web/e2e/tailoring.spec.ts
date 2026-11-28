/**
 * Resume tailoring on the fake provider: start a draft from a match card and
 * watch it finish; then a draft with real edits (the model's reply scripted
 * by helpers/tailor_draft.py, everything after it real), accepted in part,
 * approved, downloaded, applied, read-only, and listed on the Resume route.
 */
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";

import { e2eDb, shot, signIn } from "./helpers/session";

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };
const BACKEND = path.resolve(__dirname, "../../backend");

const PROFILE = {
  contact: { full_name: "Tara Iyer", email: "tara@example.com" },
  headline: "Backend engineer, payments",
  summary: "Backend engineer who builds payment and lending systems in Python and Go.",
  country: "IN",
  location: "Bengaluru, India",
  seniority: "senior",
  current_title: "Senior Backend Engineer",
  current_company: "Razorpay",
  years_experience: 7,
  experiences: [
    {
      company: "Razorpay",
      title: "Senior Backend Engineer",
      is_current: true,
      bullets: [
        "Rebuilt the merchant settlement ledger in Go, cutting settlement breaks by 70 percent.",
        "Mentored four engineers on payment APIs.",
      ],
    },
  ],
  skills: [{ name: "Python" }, { name: "Go" }, { name: "PostgreSQL" }],
};

function helper(args: string[]): Record<string, unknown> {
  const out = execFileSync("uv", ["run", "python", "../web/e2e/helpers/tailor_draft.py", ...args], {
    cwd: BACKEND,
    env: { ...process.env, PYTHONPATH: BACKEND, DB_NAME: e2eDb(), LLM_PROVIDER: "fake", EMBEDDING_PROVIDER: "fake", LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
  const line = out.trim().split("\n").reverse().find((l) => l.startsWith("{"));
  if (!line) throw new Error(`helper printed no JSON: ${out}`);
  return JSON.parse(line) as Record<string, unknown>;
}

async function api(page: Page) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "elip_csrf")?.value ?? "";
  return { headers: { "X-CSRF-Token": csrf } };
}

test("tailoring: start from a match, then review in part, approve, download, apply", async ({ page, context }) => {
  test.setTimeout(240_000);
  // Postings are on the open web; keep the e2e offline.
  await context.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>Posting</title>posting" }));
  await page.setViewportSize(DESKTOP);
  const email = `e2e-tailor-${Date.now()}@example.com`;
  await signIn(page, email, "/resume");
  await expect(page).toHaveURL(/\/resume$/);
  const { headers } = await api(page);
  const profileRes = await page.request.put("/api/people/profile", { headers, data: PROFILE });
  expect(profileRes.ok()).toBeTruthy();
  const profileId = ((await profileRes.json()) as { id: string }).id;

  // Matches for this profile, through the real (fake-provider) run.
  const run = await page.request.post(`/api/matching/profiles/${profileId}/runs`, { headers, data: { trigger: "on_demand" } });
  expect(run.ok()).toBeTruthy();
  const runId = ((await run.json()) as { run_id: string }).run_id;
  await expect
    .poll(async () => ((await (await page.request.get(`/api/matching/runs/${runId}`)).json()) as { state: string }).state, { timeout: 120_000 })
    .not.toBe("running");

  // Entry point: "Tailor my resume" on a match card. The fake model suggests no edits.
  await page.goto("/matches");
  const firstCard = page.getByTestId("match-card").first();
  await expect(firstCard).toBeVisible({ timeout: 30_000 });
  await shot(page, "tailor-01-match-card-1280");
  await firstCard.getByRole("button", { name: "Tailor my resume" }).click();
  await expect(page).toHaveURL(/\/resume\/tailored\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("tailoring-review")).toHaveAttribute("data-draft-status", "done", { timeout: 60_000 });
  await expect(page.getByTestId("no-edits")).toBeVisible();
  await expect(page.getByTestId("job-header")).toBeVisible();

  // A draft with edits for the same job, written through the real task body.
  const jobId = (await (await page.request.get(page.url().replace("/resume/tailored/", "/api/delivery/tailored-resumes/"))).json()) as { job_id: string };
  const { id } = helper(["draft", email, jobId.job_id]) as { id: string };
  await page.goto(`/resume/tailored/${id}`);
  const review = page.getByTestId("tailoring-review");
  await expect(review).toHaveAttribute("data-draft-status", "done");
  const edits = page.getByTestId("edit");
  await expect(edits).toHaveCount(3);
  // The truth check removed the invented one (Stripe, 40 engineers).
  await expect(page.getByTestId("truth-check")).toContainText("removed 1 change");
  await expect(page.getByTestId("decisions-left")).toHaveText("3 of 3 changes left to decide.");
  // Before and after with the changed words marked.
  await expect(edits.nth(0).getByTestId("before").locator("del")).toContainText("who builds");
  await expect(edits.nth(0).getByTestId("after").locator("ins")).toContainText("building");
  await expect(edits.nth(1)).toContainText("Experience: Senior Backend Engineer at Razorpay");
  await expect(edits.nth(1)).toContainText("Why: Puts the result first.");
  await shot(page, "tailor-02-review-1280");

  // Accept one, reject one, leave one.
  await edits.nth(1).getByRole("button", { name: "Accept" }).click();
  await expect(edits.nth(1)).toHaveAttribute("data-decision", "accepted");
  await edits.nth(2).getByRole("button", { name: "Reject" }).click();
  await expect(edits.nth(2)).toHaveAttribute("data-decision", "rejected");
  await expect(page.getByTestId("decisions-left")).toHaveText("1 of 3 changes left to decide.");
  // A decision is stored: it is still there after a reload.
  await page.reload();
  await expect(edits.nth(1)).toHaveAttribute("data-decision", "accepted");
  await expect(edits.nth(0)).toHaveAttribute("data-decision", "undecided");
  await page.setViewportSize(PHONE);
  await shot(page, "tailor-03-review-360");
  await page.setViewportSize(DESKTOP);

  // Approve: built from the accepted edit only.
  await page.getByTestId("approve").click();
  await expect(review).toHaveAttribute("data-status", "approved");
  await expect(page.getByTestId("approved")).toContainText("Built with 1 accepted change");
  await expect(page.getByRole("button", { name: "Accept" })).toHaveCount(0);

  // Download the PDF and read it back.
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const file = path.resolve(__dirname, "../test-results/artifacts", `tailored-${id}.pdf`);
  await download.saveAs(file);
  expect(readFileSync(file).subarray(0, 4).toString()).toBe("%PDF");
  const text = String(helper(["pdf-text", file]).text).replace(/\s+/g, " ");
  expect(text).toContain("Cut settlement breaks by 70 percent by rebuilding the merchant ledger in Go.");
  expect(text).toContain("Backend engineer who builds payment"); // undecided: left as it was
  expect(text).toContain("Python, Go, PostgreSQL"); // rejected reorder: left as it was
  expect(text).not.toContain("Stripe");

  // Apply: a public job opens its posting and is marked applied.
  const [popup] = await Promise.all([page.waitForEvent("popup"), page.getByTestId("apply").click()]);
  await popup.close();
  await expect(page.getByTestId("applied")).toContainText("Marked as applied");
  await shot(page, "tailor-04-approved-1280");

  // Read-only after a reload, and listed on the Resume route.
  await page.reload();
  await expect(review).toHaveAttribute("data-status", "approved");
  await expect(page.getByTestId("applied")).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept" })).toHaveCount(0);
  await page.goto("/resume");
  const items = page.getByTestId("tailored-item");
  // The first draft for this job had no edits and was undecided, so the second replaced it.
  await expect(items).toHaveCount(1);
  await expect(items.filter({ hasText: "Applied" })).toHaveCount(1);
  await shot(page, "tailor-05-resume-list-1280");
});

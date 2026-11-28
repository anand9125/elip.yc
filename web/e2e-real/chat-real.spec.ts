/**
 * P2-S7 real run: Asha Rao (the real-index user with kept matches) talks to
 * the agent with real OpenAI calls, states a dealbreaker, asks about her
 * matches, then tailors her resume for one kept match, reviews it and
 * approves it. Not part of `make e2e`. Run with the API, worker and web app
 * already up on the session database:
 *
 *   REAL_API_LOG=<api json log> REAL_EMAIL=<her email> WEB_URL=http://localhost:3117 \
 *     pnpm exec playwright test -c e2e-real/playwright.real.config.ts chat-real
 */
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { codeFromLog } from "./log";

const SHOTS = path.resolve(__dirname, "../test-results/p2-s7-real", process.env.RUN_DIR ?? "");
const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
const DESKTOP = { width: 1280, height: 860 };
const PHONE = { width: 360, height: 780 };

/** Send a message and record the reply's visible text length each time it changes, until it ends. */
async function sendAndWatch(page: Page, text: string) {
  const before = await page.getByTestId("assistant-message").count();
  await page.evaluate(() => {
    const w = window as unknown as { __samples: Array<[number, number, string]> };
    w.__samples = [];
    const start = performance.now();
    const thread = document.querySelector('[data-testid="thread"]')!;
    const obs = new MutationObserver(() => {
      const replies = thread.querySelectorAll('[data-testid="assistant-message"]');
      const last = replies[replies.length - 1] as HTMLElement | undefined;
      if (!last) return;
      const len = Array.from(last.querySelectorAll('[data-testid="reply-text"]')).map((n) => n.textContent ?? "").join("").length;
      const prev = w.__samples[w.__samples.length - 1];
      if (!prev || prev[1] !== len || prev[2] !== last.dataset.status) w.__samples.push([Math.round(performance.now() - start), len, last.dataset.status ?? ""]);
    });
    obs.observe(thread, { subtree: true, childList: true, characterData: true, attributes: true });
  });
  const input = page.getByLabel("Message your recruiter");
  await input.fill(text);
  await input.press("Enter");
  await expect(page.getByTestId("assistant-message")).toHaveCount(before + 1);
  const reply = page.getByTestId("assistant-message").last();
  return reply;
}

async function samples(page: Page): Promise<Array<[number, number, string]>> {
  return page.evaluate(() => (window as unknown as { __samples: Array<[number, number, string]> }).__samples);
}

test("P2-S7 real run: chat, dealbreaker, matches, tailoring", async ({ page }) => {
  process.env.E2E_API_LOG = process.env.REAL_API_LOG;
  const email = process.env.REAL_EMAIL!;
  mkdirSync(SHOTS, { recursive: true });
  const log: Record<string, unknown> = { email };
  await page.setViewportSize(DESKTOP);
  await page.goto("/sign-in?next=%2Fchat%2Fnew");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Email me a code" }).click();
  await page.getByLabel("Digit 1 of 6").click();
  await page.keyboard.type(await codeFromLog(email));
  await expect(page).toHaveURL(/\/chat\/new$/);
  await expect(page.getByTestId("chat-first-time")).toBeVisible();
  await shot(page, "01-chat-first-time-1280");

  // 1. A dealbreaker.
  let reply = await sendAndWatch(page, process.env.DEALBREAKER ?? "One more dealbreaker: I won't join a company with fewer than 50 people.");
  await expect(reply.getByTestId("reply-text").first()).toBeVisible({ timeout: 60_000 });
  await shot(page, "02-chat-streaming-1280");
  await expect(reply).not.toHaveAttribute("data-status", "streaming", { timeout: 120_000 });
  log.turn1 = { status: await reply.getAttribute("data-status"), samples: await samples(page), text: await reply.innerText() };
  const note = reply.getByTestId("memory-note");
  log.memoryNote = (await note.count()) ? await note.innerText() : null;
  await shot(page, "03-chat-dealbreaker-noted-1280");

  // 2. Her matches.
  reply = await sendAndWatch(page, process.env.MATCHES_ASK ?? "What are my kept matches? Show me the best ones.");
  await expect(reply).not.toHaveAttribute("data-status", "streaming", { timeout: 180_000 });
  log.turn2 = {
    status: await reply.getAttribute("data-status"),
    samples: await samples(page),
    tools: await reply.getByTestId("tool-line").evaluateAll((els) => els.map((e) => `${e.getAttribute("data-tool")}:${e.getAttribute("data-state")}`)),
    text: await reply.innerText(),
  };
  await shot(page, "04-chat-matches-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "05-chat-matches-360");
  await page.setViewportSize(DESKTOP);
  log.conversationUrl = page.url();

  // 3. Open one kept match from the chat card and tailor for it.
  const card = reply.getByTestId("match-result").nth(Number(process.env.MATCH_INDEX ?? 0));
  await expect(card).toBeVisible();
  log.matchCard = await card.innerText();
  await card.click();
  await expect(page).toHaveURL(/\/matches\?match=/);
  const focused = page.locator(`[data-testid="match-card"][data-open="true"]`).first();
  await expect(focused).toBeVisible({ timeout: 30_000 });
  await shot(page, "06-match-from-chat-1280");
  await focused.getByRole("button", { name: "Tailor my resume" }).click();
  await expect(page).toHaveURL(/\/resume\/tailored\//);
  const review = page.getByTestId("tailoring-review");
  await shot(page, "07-tailoring-drafting-1280");
  await expect(review).toHaveAttribute("data-draft-status", /done|failed/, { timeout: 240_000 });
  log.draftUrl = page.url();
  const edits = page.getByTestId("edit");
  const n = await edits.count();
  log.edits = await edits.evaluateAll((els) => els.map((e) => (e as HTMLElement).innerText));
  log.truthCheck = (await page.getByTestId("truth-check").count()) ? await page.getByTestId("truth-check").innerText() : null;
  await shot(page, "08-tailoring-review-1280");
  await page.setViewportSize(PHONE);
  await shot(page, "09-tailoring-review-360");
  await page.setViewportSize(DESKTOP);

  // 4. Accept all but one, approve, download.
  if (n > 1) {
    await edits.nth(n - 1).getByRole("button", { name: "Reject" }).click();
    await expect(edits.nth(n - 1)).toHaveAttribute("data-decision", "rejected");
  }
  if (n > 0) {
    await page.getByRole("button", { name: "Accept all" }).click();
    await expect(page.getByTestId("decisions-left")).toHaveText("Every change is decided.");
  }
  await shot(page, "10-tailoring-decided-1280");
  await page.getByTestId("approve").click();
  await expect(review).toHaveAttribute("data-status", "approved", { timeout: 60_000 });
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const pdf = path.join(SHOTS, "tailored-resume.pdf");
  await download.saveAs(pdf);
  log.pdf = pdf;
  await shot(page, "11-tailoring-approved-1280");
  await page.goto("/resume#tailored");
  await expect(page.getByTestId("tailored-item").first()).toBeVisible();
  await shot(page, "12-resume-tailored-list-1280");
  writeFileSync(path.join(SHOTS, "run.json"), JSON.stringify(log, null, 2));
});

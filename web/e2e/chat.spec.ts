/**
 * Chat on the fake provider, through the real API: the canned agent turn
 * (app/core/fake_replies.py) calls get_matches and answers from its result,
 * memory stores a dealbreaker, a reply with a numbered list and a table, the
 * note after a reload. Only transport failures are scripted in the browser
 * (helpers/chat.ts): a reply the person stops, an error event, a dropped stream.
 */
import { expect, test } from "@playwright/test";

import { installChatScript, scriptNextTurn, words } from "./helpers/chat";
import { makeProfile, runMatches, shot, signIn } from "./helpers/session";

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

test("a chat turn with a tool call and a memory note, stop, reload", async ({ page }) => {
  test.setTimeout(180_000);
  const hydration: string[] = [];
  page.on("console", (m) => {
    if (/hydrat/i.test(m.text())) hydration.push(m.text());
  });
  await installChatScript(page);
  await page.setViewportSize(DESKTOP);
  const email = `e2e-chat-${Date.now()}@example.com`;
  await signIn(page, email, "/chat");
  await expect(page).toHaveURL(/\/chat$/);
  const profileId = await makeProfile(page, "Chat Person");
  await runMatches(page, profileId);
  await page.reload();

  // First time: an invitation and starter prompts.
  await expect(page.getByTestId("chat-first-time")).toBeVisible();
  await expect(page.getByRole("button", { name: "What are my kept matches?" })).toBeVisible();
  await shot(page, "chat-01-first-time-1280");

  // A real turn: memory stores the dealbreaker, the agent calls get_matches, cards show.
  const input = page.getByLabel("Message your recruiter");
  await input.fill("No fintech, please.");
  await input.press("Shift+Enter");
  await input.pressSequentially("What are my matches?");
  await expect(input).toHaveValue("No fintech, please.\nWhat are my matches?");
  await input.press("Enter");

  const reply = page.getByTestId("assistant-message").last();
  await expect(reply).toHaveAttribute("data-status", "done");
  await expect(reply.getByTestId("memory-note")).toContainText('Noted a dealbreaker: "No fintech, please."');
  await expect(reply.getByTestId("memory-note").getByRole("link", { name: "Change this in Settings" })).toHaveAttribute("href", "/settings#preferences");
  await expect(reply.getByTestId("tool-line")).toHaveAttribute("data-state", "done");
  await expect(reply.getByTestId("tool-line")).toContainText("Looked at your matches");
  const cards = reply.getByTestId("match-result");
  await expect(cards.first()).toHaveAttribute("href", /^\/matches\?match=[0-9a-f-]{36}$/);
  const count = await cards.count();
  expect(count).toBeGreaterThan(0);
  await expect(reply.getByTestId("reply-text")).toContainText(`You have ${count} kept matches.`);
  await expect(reply.getByTestId("caret")).toHaveCount(0);
  await expect(input).toHaveAttribute("aria-disabled", "false");
  await expect(input).toBeFocused();
  await expect(page.getByTestId("chat-announcer")).toContainText("kept matches");
  await shot(page, "chat-03-turn-done-1280");

  // The interview: a numbered list that counts 1, 2, 3, with bold, no raw Markdown.
  await input.fill("Hello");
  await input.press("Enter");
  const interview = page.getByTestId("assistant-message").last();
  await expect(interview).toHaveAttribute("data-status", "done");
  await expect(interview.locator("ol")).toHaveCount(1);
  await expect(interview.locator("ol li")).toHaveCount(3);
  await expect(interview.locator("ol strong").first()).toHaveText("What you want next");
  await expect(interview).not.toContainText("**");

  // A wide table and a long word stay inside the column; the table scrolls on its own.
  await input.fill("Show me how you work as a table");
  await input.press("Enter");
  const tabled = page.getByTestId("assistant-message").last();
  await expect(tabled.getByTestId("chat-table").locator("th")).toHaveCount(3);
  await expect(tabled).not.toContainText("|---");

  // After a reload the memory note is still on the first reply.
  await page.reload();
  await expect(page.getByTestId("assistant-message").first().getByTestId("memory-note")).toContainText('Noted a dealbreaker: "No fintech, please."');
  await expect(page.getByTestId("assistant-message").nth(1).locator("ol li")).toHaveCount(3);

  // Stop: a reply that never ends until the person stops it.
  await scriptNextTurn(page, [
    { event: { type: "message_start", conversation_id: "x", user_message_id: "u2", message_id: "m2" } },
    ...words("Here is a long answer that keeps going "),
    { hang: true },
  ]);
  await input.fill("Tell me everything.");
  await input.press("Enter");
  const stopped = page.getByTestId("assistant-message").last();
  await expect(stopped.getByTestId("reply-text")).toContainText("keeps going");
  await page.getByTestId("stop").click();
  await expect(stopped).toHaveAttribute("data-status", "stopped");
  await expect(stopped.getByTestId("stopped")).toBeVisible();
  await expect(page.getByTestId("stop")).toHaveCount(0);
  await expect(input).toBeFocused();

  // An error event: shown honestly, and the message can be sent again.
  await scriptNextTurn(page, [
    { event: { type: "message_start", conversation_id: "x", user_message_id: "u3", message_id: "m3" } },
    { event: { type: "error", code: "llm_error", message: "The model did not answer. Please try again." } },
    { event: { type: "message_end", message_id: "m3", stop_reason: "error", input_tokens: 0, output_tokens: 0 } },
  ]);
  await input.fill("Are there remote jobs?");
  await input.press("Enter");
  const failed = page.getByTestId("assistant-message").last();
  await expect(failed.getByTestId("reply-error")).toContainText("The model did not answer. Please try again.");
  await shot(page, "chat-04-error-1280");
  // "Try again" goes to the real API this time: the canned interview.
  await failed.getByRole("button", { name: "Try again" }).click();
  const real = page.getByTestId("assistant-message").last();
  await expect(real).toHaveAttribute("data-status", "done");
  await expect(real).toContainText("What you want next");

  // The address names the conversation; reload brings back what was stored.
  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}$/);
  const url = page.url();
  await page.reload();
  await expect(page.getByTestId("user-message").last()).toContainText("Are there remote jobs?");
  await expect(page.getByTestId("assistant-message").last()).toContainText("What you want next");
  await expect(page.getByTestId("conversation-list").getByRole("link", { name: /No fintech, please/ })).toHaveAttribute("aria-current", "page");

  // A second conversation, then the back button returns to the first.
  await page.getByTestId("new-conversation").click();
  await expect(page.getByTestId("chat-first-time")).toBeVisible();
  await page.getByRole("button", { name: "Find me new matches" }).click();
  await expect(page.getByTestId("assistant-message").last()).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("conversation-list").getByRole("link")).toHaveCount(2);
  await page.goBack();
  await expect(page).toHaveURL(url);
  await expect(page.getByTestId("user-message").last()).toContainText("Are there remote jobs?");

  // Phone: the list is its own view; a conversation opens on its own with a way back.
  await page.setViewportSize(PHONE);
  await page.goto("/chat");
  await expect(page.getByTestId("conversation-list")).toBeVisible();
  await expect(page.getByLabel("Message your recruiter")).toBeHidden();
  await shot(page, "chat-05-list-360");
  await page.getByTestId("conversation-list").getByRole("link", { name: /No fintech, please/ }).click();
  await expect(page.getByLabel("Message your recruiter")).toBeVisible();
  await expect(page.getByTestId("conversation-list")).toBeHidden();
  // At 360 px nothing makes the page scroll sideways: long replies, a long word, the table.
  await page.goto(url);
  await expect(page.getByTestId("chat-table").first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  const table = page.getByTestId("chat-table").first();
  expect(await table.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  await table.scrollIntoViewIfNeeded();
  await shot(page, "chat-06-conversation-360");
  await page.getByRole("link", { name: "All conversations" }).click();
  await expect(page.getByTestId("conversation-list")).toBeVisible();
  // The P2-S7 hydration warning on the chat input does not come back.
  expect(hydration).toEqual([]);
});

test("a dropped connection reloads the stored messages", async ({ page }) => {
  await installChatScript(page);
  await page.setViewportSize(DESKTOP);
  await signIn(page, `e2e-chat-drop-${Date.now()}@example.com`, "/chat/new");
  await expect(page).toHaveURL(/\/chat\/new$/);
  await makeProfile(page, "Drop Person");
  await page.reload();
  // A real turn first, so there is something stored.
  const input = page.getByLabel("Message your recruiter");
  await input.fill("Hello");
  await input.press("Enter");
  await expect(page.getByTestId("assistant-message").last()).toHaveAttribute("data-status", "done");
  // Then a stream that ends before message_end, as when the network drops.
  await scriptNextTurn(page, [
    { event: { type: "message_start", conversation_id: "x", user_message_id: "u", message_id: "never-stored" } },
    ...words("Half an ans"),
  ]);
  await input.fill("Second message");
  await input.press("Enter");
  await expect(page.getByTestId("chat-notice")).toBeVisible();
  // The stored conversation comes back (the scripted turn was never stored).
  await expect(page.getByTestId("user-message")).toHaveCount(1, { timeout: 15_000 });
  await expect(page.getByTestId("assistant-message").last()).toContainText("What you want next");
});

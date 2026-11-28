/**
 * Chat on the fake provider: a turn with a tool call and a memory note (the
 * stream scripted in the browser, see helpers/chat.ts), stop, a real turn
 * through the API, reload, the back button, the phone layout.
 */
import { expect, test } from "@playwright/test";

import { installChatScript, scriptNextTurn, words } from "./helpers/chat";
import { makeProfile, shot, signIn } from "./helpers/session";

const DESKTOP = { width: 1280, height: 800 };
const PHONE = { width: 360, height: 740 };

test("a chat turn with a tool call and a memory note, stop, reload", async ({ page }) => {
  test.setTimeout(120_000);
  await installChatScript(page);
  await page.setViewportSize(DESKTOP);
  const email = `e2e-chat-${Date.now()}@example.com`;
  await signIn(page, email, "/chat");
  await expect(page).toHaveURL(/\/chat$/);
  await makeProfile(page, "Chat Person");
  await page.reload();

  // First time: an invitation and starter prompts.
  await expect(page.getByTestId("chat-first-time")).toBeVisible();
  await expect(page.getByRole("button", { name: "What are my kept matches?" })).toBeVisible();
  await shot(page, "chat-01-first-time-1280");

  // A scripted turn: memory note, text streaming word by word, a tool call that resolves.
  await scriptNextTurn(page, [
    { event: { type: "message_start", conversation_id: "x", user_message_id: "u1", message_id: "m1" } },
    {
      event: {
        type: "memory_update",
        ok: true,
        learned: ['Noted a dealbreaker: "No fintech, please."'],
        clarify: null,
        created: ["p1"],
        closed: [],
      },
    },
    ...words("Got it: no fintech. Let me look at your matches. "),
    { delay: 300, event: { type: "tool_call", call_id: "call_1", name: "get_matches", arguments: { status: "kept" } } },
    {
      delay: 900,
      event: {
        type: "tool_result",
        call_id: "call_1",
        name: "get_matches",
        ok: true,
        result: {
          matches: [
            {
              match_id: "01a222f9-fd22-7635-880b-a057a98b8c8d",
              job_id: "01a222cf-73dd-7721-bbc6-40cba993d8e6",
              title: "Team Lead - Software Engineer",
              company: "Adyen",
              status: "kept",
              label: "stretch",
              headline_reason: 'Your payments work fits <b>this</b> team [profile: "payment routing"]',
            },
          ],
        },
      },
    },
    ...words("You have **one** kept match: Team Lead at Adyen, a stretch.", 80),
    { delay: 100, event: { type: "message_end", message_id: "m1", stop_reason: "done", input_tokens: 10, output_tokens: 20 } },
  ]);
  const input = page.getByLabel("Message your recruiter");
  await input.fill("No fintech, please.");
  await input.press("Shift+Enter");
  await input.pressSequentially("What are my matches?");
  await expect(input).toHaveValue("No fintech, please.\nWhat are my matches?");
  await input.press("Enter");

  const reply = page.getByTestId("assistant-message").last();
  // While it streams: the caret, the stop button, the input read-only but focused.
  await expect(reply.getByTestId("caret")).toBeVisible();
  await expect(page.getByTestId("stop")).toBeVisible();
  await expect(input).toHaveAttribute("aria-disabled", "true");
  await expect(input).toBeFocused();
  await expect(reply.getByTestId("memory-note")).toContainText('Noted a dealbreaker: "No fintech, please."');
  await expect(reply.getByTestId("memory-note").getByRole("link", { name: "Change this in Settings" })).toHaveAttribute("href", "/settings#preferences");
  // Text arrives in pieces: read it twice while streaming and see it grow.
  const early = await reply.getByTestId("reply-text").first().innerText();
  await expect(reply.getByTestId("tool-line")).toHaveAttribute("data-state", "running");
  await expect(reply.getByTestId("tool-line")).toContainText("Looking at your matches");
  await shot(page, "chat-02-streaming-tool-1280");
  await expect(reply.getByTestId("tool-line")).toHaveAttribute("data-state", "done");
  await expect(reply.getByTestId("tool-line")).toContainText("Looked at your matches");
  const card = reply.getByTestId("match-result");
  await expect(card).toHaveAttribute("href", "/matches?match=01a222f9-fd22-7635-880b-a057a98b8c8d");
  // The posting's markup is shown as text, never as HTML.
  await expect(card).toContainText("Your payments work fits <b>this</b> team");
  await expect(card.locator("b")).toHaveCount(0);
  await expect(reply).toHaveAttribute("data-status", "done");
  const full = await reply.innerText();
  expect(full.length).toBeGreaterThan(early.length);
  await expect(reply.locator("strong")).toHaveText("one");
  await expect(reply.getByTestId("caret")).toHaveCount(0);
  await expect(input).toHaveAttribute("aria-disabled", "false");
  await expect(input).toBeFocused();
  await expect(page.getByTestId("chat-announcer")).toContainText("You have one kept match");
  await shot(page, "chat-03-turn-done-1280");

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
  // "Try again" goes to the real API this time (fake provider: "fake reply").
  await failed.getByRole("button", { name: "Try again" }).click();
  const real = page.getByTestId("assistant-message").last();
  await expect(real).toHaveAttribute("data-status", "done");
  await expect(real).toContainText("fake reply");

  // The address names the conversation; reload brings back what was stored.
  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}$/);
  const url = page.url();
  await page.reload();
  await expect(page.getByTestId("user-message").last()).toContainText("Are there remote jobs?");
  await expect(page.getByTestId("assistant-message").last()).toContainText("fake reply");
  await expect(page.getByTestId("conversation-list").getByRole("link", { name: /Are there remote jobs\?/ })).toHaveAttribute("aria-current", "page");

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
  await page.getByTestId("conversation-list").getByRole("link", { name: /Are there remote jobs\?/ }).click();
  await expect(page.getByLabel("Message your recruiter")).toBeVisible();
  await expect(page.getByTestId("conversation-list")).toBeHidden();
  await shot(page, "chat-06-conversation-360");
  await page.getByRole("link", { name: "All conversations" }).click();
  await expect(page.getByTestId("conversation-list")).toBeVisible();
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
  await expect(page.getByTestId("assistant-message").last()).toContainText("fake reply");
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
  await expect(page.getByTestId("assistant-message").last()).toContainText("fake reply");
});

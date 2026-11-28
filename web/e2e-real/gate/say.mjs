// Send one chat message in the walk-through conversation and print the reply.
// SAY: the message. SHOT: screenshot name. CONV_FILE keeps the conversation url.
// START=link: open Chat through the Resume page's "Tell your recruiter in Chat" link.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
const CONV = process.env.CONV_FILE;

export default async function step_say({ page, shot }) {
  if (process.env.START === "link") {
    await page.goto("/resume");
    await page.getByRole("button", { name: "Next: what you want" }).click().catch(() => {});
    await page.getByRole("link", { name: "Tell your recruiter in Chat" }).click();
    await page.waitForURL(/\/chat\/new$/);
  } else {
    await page.goto(existsSync(CONV) ? readFileSync(CONV, "utf8").trim() : "/chat/new");
  }
  await page.waitForLoadState("networkidle");
  const before = await page.getByTestId("assistant-message").count();
  const input = page.getByLabel("Message your recruiter");
  await input.fill(process.env.SAY);
  const t = Date.now();
  await input.press("Enter");
  const reply = page.getByTestId("assistant-message").nth(before);
  await reply.waitFor();
  await page.waitForFunction((i) => document.querySelectorAll('[data-testid="assistant-message"]')[i]?.getAttribute("data-status") !== "streaming", before, { timeout: 120000 });
  console.log(`reply in ${((Date.now() - t) / 1000).toFixed(1)} s, status ${await reply.getAttribute("data-status")}`);
  await page.waitForURL(/\/chat\/[0-9a-f-]{36}$/);
  writeFileSync(CONV, page.url());
  const note = reply.getByTestId("memory-note");
  if (await note.count()) console.log("MEMORY NOTE:", (await note.innerText()).replace(/\n/g, " | "));
  for (const tool of await reply.getByTestId("tool-line").all()) console.log("TOOL:", await tool.getAttribute("data-tool"), (await tool.innerText()).replace(/\n/g, " | ").slice(0, 600));
  const text = (await reply.getByTestId("reply-text").allInnerTexts()).join("\n");
  console.log("REPLY:\n" + text);
  console.log("raw markdown in reply:", /\*\*|\|\s*---|^#{1,6} |\[[^\]]+\]\(/m.test(text));
  if (process.env.SHOT) await shot(process.env.SHOT);
}

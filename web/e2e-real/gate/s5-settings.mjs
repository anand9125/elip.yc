// Step 5b: Settings shows the change; the memory note survives a reload of the chat.
import { readFileSync } from "node:fs";
export default async function step_s5_settings({ page, shot }) {
  await page.goto("/settings#preferences");
  await page.waitForLoadState("networkidle");
  const prefs = page.locator("#preferences");
  await prefs.scrollIntoViewIfNeeded();
  console.log("SETTINGS:\n" + (await prefs.innerText()).slice(0, 2000));
  await shot("05b-settings-preferences");
  await page.goto(readFileSync(process.env.CONV_FILE, "utf8").trim());
  await page.waitForLoadState("networkidle");
  const notes = page.getByTestId("memory-note");
  console.log("memory notes after reload:", await notes.count());
  await notes.last().scrollIntoViewIfNeeded();
  await shot("05c-chat-after-reload-notes-kept", { fullPage: false });
}

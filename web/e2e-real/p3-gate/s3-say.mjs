// 3. One message to the hiring assistant (SAY), printed with its tool calls and cards. SHOT names the screenshot.
export default async function s3({ open, shot, state, save }) {
  const page = await open("owner");
  await page.goto(state.conversation ?? "/company/chat/new");
  await page.waitForLoadState("networkidle");
  const before = await page.getByTestId("assistant-message").count();
  await page.getByLabel("Message your hiring assistant").fill(process.env.SAY);
  const t = Date.now();
  await page.getByRole("button", { name: "Send" }).click();
  const reply = page.getByTestId("assistant-message").nth(before);
  await reply.waitFor();
  await page.waitForFunction(
    (i) => document.querySelectorAll('[data-testid="assistant-message"]')[i]?.getAttribute("data-status") !== "streaming",
    before,
    { timeout: 180000 },
  );
  console.log(`reply in ${((Date.now() - t) / 1000).toFixed(1)} s, status ${await reply.getAttribute("data-status")}`);
  await page.waitForURL(/\/company\/chat\/[0-9a-f-]{36}$/);
  state.conversation = new URL(page.url()).pathname;
  for (const tool of await reply.getByTestId("tool-line").all())
    console.log("TOOL:", await tool.getAttribute("data-tool"), (await tool.innerText()).replace(/\n/g, " | ").slice(0, 400));
  const role = reply.getByTestId("role-card");
  if (await role.count()) {
    state.role = await role.getAttribute("href");
    console.log("ROLE CARD:", state.role, (await role.innerText()).replace(/\n/g, " | "));
  }
  console.log("REPLY TEXT:\n" + (await reply.innerText()));
  save();
  if (process.env.SHOT) await shot(page, process.env.SHOT);
}

// C3. The agent's interview: open Chat from the Resume page and talk. Paid: agent.turn, memory.
// SAYS: messages separated by " || " (default: the walk's interview).
const DEFAULT = [
  "Hi. I want my next role to be a frontend or full-stack engineer job, React and TypeScript, ideally on a product used by learners or teachers.",
  "Remote from India is best. Hybrid in Pune is fine. I will not take anything fully on site five days a week.",
  "Never anything in gambling, betting or crypto. And I need at least 18 lakh rupees a year.",
  "That is right. Please look for roles now.",
].join(" || ");
export default async function c3({ open, shot, state, save, say }) {
  const page = await open("cand");
  if (state.cand.conv) await page.goto(state.cand.conv);
  else {
    await page.goto("/resume");
    await page.getByRole("button", { name: "Next: what you want" }).click().catch(() => {});
    const link = page.getByRole("link", { name: "Tell your recruiter in Chat" });
    if (await link.count()) await link.click(); else await page.goto("/chat/new");
    await page.waitForURL(/\/chat\/new$/);
  }
  await page.waitForLoadState("networkidle");
  const says = (process.env.SAYS ?? DEFAULT).split(" || ");
  for (const s of says) {
    await say(page, s);
    await page.waitForURL(/\/chat\/[0-9a-f-]{36}$/);
    state.cand.conv = new URL(page.url()).pathname;
    save();
  }
  await shot(page, process.env.SHOT ?? "c3-interview");
}

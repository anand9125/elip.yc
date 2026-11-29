// K3. The owner describes a role to the hiring assistant in plain words; it asks follow-ups,
// repeats the role back, and publishes only when told. Paid: agent.company_turn, role_intake.
// SAYS: messages separated by " || ".
const DEFAULT = [
  "We need a frontend engineer for our learning app for school students.",
  "They will own the student practice screens and the teacher dashboard, in React and TypeScript, and make them fast on cheap Android phones.",
  "Three or more years of React and TypeScript, and they must care about accessibility. Remote from India or hybrid in Bengaluru.",
  "Pay is 20 to 30 lakh rupees a year.",
  "Looks good, publish it.",
].join(" || ");
export default async function k3({ open, shot, state, save, say }) {
  const page = await open("owner");
  await page.goto(state.conversation ?? "/company/chat/new");
  await page.waitForLoadState("networkidle");
  for (const s of (process.env.SAYS ?? DEFAULT).split(" || ")) {
    const reply = await say(page, s, { company: true });
    await page.waitForURL(/\/company\/chat\/[0-9a-f-]{36}$/);
    state.conversation = new URL(page.url()).pathname;
    const role = reply.getByTestId("role-card");
    if (await role.count()) {
      state.role = await role.first().getAttribute("href");
      console.log("ROLE CARD:", state.role);
    }
    save();
  }
  await shot(page, "k3-role-chat");
}

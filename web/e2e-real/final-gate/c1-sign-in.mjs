// C1. A new person signs in with a code from the mail inbox, and is sent to Resume.
export default async function c1({ open, shot, state, save, signIn }) {
  state.cand = { email: `sneha.k.${Date.now().toString(36)}@example.com` };
  save();
  const page = await open("cand");
  await page.goto("/");
  await shot(page, "c1a-signed-out-home");
  await signIn(page, state.cand.email, "/", "c1b");
  await page.waitForLoadState("networkidle");
  console.log("landed on", page.url());
  await shot(page, "c1c-signed-in");
}

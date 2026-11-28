// Step 7b: the in-app notification for the digest, and a digest link opening its match.
export default async function step_s7_notification({ page, shot }) {
  await page.goto("/matches");
  await page.waitForLoadState("networkidle");
  await shot("07a-bell-unread", { fullPage: false, clip: { x: 0, y: 0, width: 240, height: 80 } });
  await page.goto("/notifications");
  await page.waitForLoadState("networkidle");
  console.log("NOTIFICATIONS:\n" + (await page.locator("main").innerText()).slice(0, 1200));
  await shot("07b-notifications");
  await page.goto(`/matches/${process.env.MATCH_ID}`);
  await page.waitForURL(/\/matches\?match=/);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(800);
  console.log("opened card:", await page.locator(`#match-${process.env.MATCH_ID}`).getAttribute("data-open"));
  await shot("07c-digest-link-opens-match", { fullPage: false });
}

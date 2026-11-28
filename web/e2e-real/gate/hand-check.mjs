// After merging main, on the fake provider: held-back group and run counts on Matches;
// a table and a numbered list in Chat.
export default async function step_hand_check({ page, shot }) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "elip_csrf")?.value ?? "";
  const headers = { "X-CSRF-Token": csrf };
  const prof = await page.request.put("/api/people/profile", { headers, data: { contact: { full_name: "Hand Check" }, headline: "Backend engineer, payments", country: "IN", location: "Bengaluru, India", seniority: "senior", summary: "Backend engineer who builds payment systems in Python and Go.", skills: [{ name: "Python" }, { name: "Go" }] } });
  const pid = (await prof.json()).id;
  const run = await (await page.request.post(`/api/matching/profiles/${pid}/runs`, { headers, data: { trigger: "on_demand" } })).json();
  for (let i = 0; i < 120; i++) { const s = (await (await page.request.get(`/api/matching/runs/${run.run_id}`)).json()).state; if (s !== "running") break; await page.waitForTimeout(1000); }
  await page.goto("/matches");
  await page.getByTestId("run-summary").waitFor();
  await page.waitForLoadState("networkidle");
  console.log("SUMMARY:", (await page.getByTestId("run-summary").innerText()).replace(/\n/g, " | "));
  await shot("hand-01-matches");
  await page.getByRole("tab", { name: /Set aside/ }).click();
  const held = page.getByTestId("held-back");
  console.log("held-back group:", await held.count(), "items:", await page.getByTestId("held-back-item").count());
  if (await held.count()) { await held.scrollIntoViewIfNeeded(); console.log((await held.innerText()).split("\n").slice(0, 4).join(" | ")); }
  await shot("hand-02-set-aside");
  await page.goto("/chat/new");
  const input = page.getByLabel("Message your recruiter");
  for (const msg of ["Hello", "Show me how you work as a table"]) {
    const n = await page.getByTestId("assistant-message").count();
    await input.fill(msg); await input.press("Enter");
    await page.waitForFunction((i) => document.querySelectorAll('[data-testid="assistant-message"]')[i]?.getAttribute("data-status") === "done", n);
  }
  const msgs = page.getByTestId("assistant-message");
  console.log("ol items:", await msgs.nth(0).locator("ol li").count(), "start:", await msgs.nth(0).locator("ol").getAttribute("start"));
  console.log("table headers:", await msgs.nth(1).locator("th").allInnerTexts(), "raw pipes:", (await msgs.nth(1).innerText()).includes("|---"));
  await shot("hand-03-chat");
}

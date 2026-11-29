// C4. Matches from the run started in chat: kept, one opened, the set-aside list with reasons.
export default async function c4({ open, shot, state, save, sql }) {
  const page = await open("cand");
  await page.goto("/matches");
  const t = Date.now();
  await page.getByTestId("run-summary").filter({ hasNotText: "Searching now" }).waitFor({ timeout: 300000 });
  await page.waitForFunction(() => !document.querySelector('[data-testid="funnel"]'), null, { timeout: 300000 });
  console.log(`waited ${((Date.now() - t) / 1000).toFixed(1)} s for the run`);
  console.log("SUMMARY:", (await page.getByTestId("run-summary").innerText()).replace(/\n/g, " | "));
  await shot(page, process.env.P ?? "c4a-matches");
  const cards = page.getByTestId("match-card");
  console.log("kept cards:", await cards.count());
  for (const c of (await cards.all()).slice(0, 20)) console.log(" -", (await c.innerText()).split("\n").slice(0, 4).join(" | "));
  if (await cards.count()) {
    await cards.first().getByRole("button").first().click();
    await page.waitForTimeout(500);
    console.log("OPENED:\n" + (await cards.first().innerText()).slice(0, 1500));
    await shot(page, (process.env.P ?? "c4a-matches") + "-opened");
  }
  await page.getByRole("tab", { name: /Set aside/ }).click();
  await page.getByTestId("set-aside").waitFor();
  console.log("SET ASIDE:\n" + (await page.getByTestId("set-aside").innerText()).slice(0, 2500));
  await shot(page, (process.env.P ?? "c4") + "-set-aside");
  console.log("PREFS:", JSON.stringify(sql("select kind, dimension, operator, statement from preferences where profile_id = %s and closed_at is null and active", state.cand.pid)));
}

// Step 4: the run started from chat; matches, one opened, the set-aside list.
export default async function step_s4_matches({ page, shot }) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/matches");
  const t = Date.now();
  await page.getByTestId("run-summary").filter({ hasNotText: "Searching now" }).waitFor({ timeout: 240000 });
  await page.waitForFunction(() => !document.querySelector('[data-testid="funnel"]'), null, { timeout: 240000 });
  console.log(`waited ${((Date.now() - t) / 1000).toFixed(1)} s for the run`);
  console.log("SUMMARY:", (await page.getByTestId("run-summary").innerText()).replace(/\n/g, " | "));
  await shot("04a-matches");
  const cards = page.getByTestId("match-card");
  console.log("kept cards:", await cards.count());
  for (const c of (await cards.all()).slice(0, 30)) console.log(" -", (await c.innerText()).split("\n").slice(0, 4).join(" | "));
  await cards.first().getByRole("button").first().click();
  await page.waitForTimeout(500);
  await shot("04b-match-opened", { fullPage: false });
  console.log("OPENED:\n" + (await cards.first().innerText()).slice(0, 1500));
  await page.getByRole("tab", { name: /Set aside/ }).click();
  await page.getByTestId("set-aside").waitFor();
  await shot("04c-set-aside");
  console.log("SET ASIDE:\n" + (await page.getByTestId("set-aside").innerText()).slice(0, 3000));
}

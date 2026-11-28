// Step 6: tailor for the first kept match; accept some, reject one, approve, download. Paid: delivery.tailor_resume.
import path from "node:path";
export default async function step_s6_tailor({ page, shot, SHOTS }) {
  await page.goto("/matches");
  const card = page.getByTestId("match-card").first();
  await card.waitFor();
  console.log("MATCH:", (await card.innerText()).split("\n").slice(0, 3).join(" | "));
  const t = Date.now();
  await card.getByRole("button", { name: "Tailor my resume" }).click();
  await page.waitForURL(/\/resume\/tailored\//);
  const review = page.getByTestId("tailoring-review");
  await page.waitForFunction(() => ["done", "failed"].includes(document.querySelector('[data-testid="tailoring-review"]')?.getAttribute("data-draft-status") ?? ""), null, { timeout: 180000 });
  console.log(`draft ${await review.getAttribute("data-draft-status")} in ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await shot("06a-tailor-review");
  const edits = page.getByTestId("edit");
  const n = await edits.count();
  console.log("edits:", n);
  for (let i = 0; i < n; i++) console.log(`EDIT ${i}:`, (await edits.nth(i).innerText()).replace(/\n+/g, " | ").slice(0, 700));
  const truth = page.getByTestId("truth-check");
  if (await truth.count()) console.log("TRUTH CHECK:", (await truth.innerText()).replace(/\n+/g, " | "));
  // Accept all but the last, reject the last.
  for (let i = 0; i < n - 1; i++) await edits.nth(i).getByRole("button", { name: "Accept" }).click();
  await edits.nth(n - 1).getByRole("button", { name: "Reject" }).click();
  await page.waitForTimeout(500);
  await shot("06b-tailor-decided");
  await page.getByTestId("approve").click();
  await page.getByTestId("approved").waitFor();
  console.log("APPROVED:", (await page.getByTestId("approved").innerText()).replace(/\n+/g, " | "));
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const file = path.join(SHOTS, "06-tailored-resume.pdf");
  await download.saveAs(file);
  console.log("PDF saved:", file);
  await shot("06c-tailor-approved-downloaded");
  await page.goto("/resume#tailored");
  await page.getByTestId("tailored-item").first().waitFor();
  console.log("LIST:", (await page.getByTestId("tailored-list").innerText()).replace(/\n+/g, " | "));
  await page.getByTestId("tailored-list").scrollIntoViewIfNeeded();
  await shot("06d-resume-tailored-list", { fullPage: false });
}

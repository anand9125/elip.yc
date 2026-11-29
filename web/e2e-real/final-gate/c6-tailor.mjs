// C6. Tailor the resume for the first kept match: every edit old -> new, accept some,
// reject one, approve, download the PDF. Paid: delivery.tailor_resume.
import path from "node:path";
export default async function c6({ open, shot, state, save, SHOTS }) {
  const page = await open("cand");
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
  await shot(page, "c6a-tailor-review");
  const edits = page.getByTestId("edit");
  const n = await edits.count();
  console.log("edits:", n);
  for (let i = 0; i < n; i++) console.log(`EDIT ${i}:`, (await edits.nth(i).innerText()).replace(/\n+/g, " | ").slice(0, 500));
  for (let i = 0; i < n - 1; i++) await edits.nth(i).getByRole("button", { name: "Accept" }).click();
  if (n > 1) await edits.nth(n - 1).getByRole("button", { name: "Reject" }).click();
  await page.waitForTimeout(500);
  await page.getByTestId("approve").click();
  await page.getByTestId("approved").waitFor({ timeout: 60000 });
  console.log("APPROVED:", (await page.getByTestId("approved").innerText()).replace(/\n+/g, " | "));
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download").click()]);
  const file = path.join(SHOTS, "c6-tailored-resume.pdf");
  await download.saveAs(file);
  console.log("PDF saved:", file);
  await shot(page, "c6b-approved-downloaded");
  state.cand.tailored = page.url();
  save();
}

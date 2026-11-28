// Step 2: home sends a new person to Resume; upload Priya's PDF, review, save. Paid: people.parse_resume.
import path from "node:path";
const RESUME = path.resolve(import.meta.dirname, "../../../backend/fixtures/resumes/priya-nair.pdf");

export default async function step_s2_resume({ page, shot }) {
  await page.goto("/");
  await page.waitForURL(/\/resume$/);
  await page.waitForLoadState("networkidle");
  await shot("02a-home-sends-new-person-to-resume");
  const t = Date.now();
  await page.getByLabel("Choose a resume file").setInputFiles(RESUME);
  await page.getByRole("heading", { name: "Check what we read" }).waitFor({ timeout: 120000 });
  console.log(`parse took ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await shot("02b-profile-review");
  console.log("experience rows:", await page.getByTestId("experience").count());
  console.log("skills:", (await page.getByTestId("skills").innerText()).replace(/\s+/g, " ").slice(0, 400));
  const drops = page.getByTestId("grounding-drops");
  if (await drops.count()) console.log("drops:", await drops.innerText());
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByText("Saved", { exact: true }).waitFor();
  await page.waitForTimeout(800);
  await shot("02c-profile-saved-led-to-preferences", { fullPage: false });
  console.log("chat option visible:", await page.getByTestId("prefs-chat-option").isVisible());
}

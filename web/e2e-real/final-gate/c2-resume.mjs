// C2. Upload a resume (real parse), check what was read, save. Paid: people.parse_resume.
import path from "node:path";
const RESUME = path.resolve(import.meta.dirname, "../../../backend/fixtures/resumes/sneha-kulkarni.pdf");
export default async function c2({ open, shot, state, save, sql }) {
  const page = await open("cand");
  await page.goto("/resume");
  await page.waitForLoadState("networkidle");
  // A wrong file first: the product should refuse it in plain words.
  await page.getByLabel("Choose a resume file").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await page.waitForTimeout(1500);
  console.log("WRONG FILE:", (await page.locator("main").innerText()).split("\n").filter((l) => /file|PDF|docx|support/i.test(l)).slice(0, 3).join(" | "));
  await shot(page, "c2a-wrong-file");
  const t = Date.now();
  await page.getByLabel("Choose a resume file").setInputFiles(RESUME);
  await page.getByRole("heading", { name: "Check what we read" }).waitFor({ timeout: 120000 });
  console.log(`parse took ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await shot(page, "c2b-profile-review");
  console.log("skills:", (await page.getByTestId("skills").innerText()).replace(/\s+/g, " ").slice(0, 300));
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByText("Saved", { exact: true }).waitFor();
  await page.waitForTimeout(800);
  await shot(page, "c2c-profile-saved");
  const [[pid]] = sql("select p.id from profiles p join users u on u.id = p.user_id where u.email = %s", state.cand.email);
  state.cand.pid = pid;
  save();
}

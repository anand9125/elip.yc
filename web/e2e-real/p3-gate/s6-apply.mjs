// 6. A second candidate opens the public job page signed out, signs in, adds a resume,
// tailors it for this job, approves it and applies with it; the company opens the
// application and downloads the resume.
import path from "node:path";

export default async function s6({ open, shot, state, save, emails, waitEmail }) {
  const owner = await open("owner");
  const roleId = state.role.split("/").pop();
  const pub = await (await owner.request.get(`/api/companies/roles/${roleId}/public-page`)).json();
  state.publicPath = pub.path;
  state.cand2 = { email: `lena.v.${Date.now().toString(36)}@example.com` };
  save();

  const c = await open("cand2");
  let t = Date.now();
  await c.goto(state.publicPath);
  await c.getByTestId("public-job").waitFor();
  console.log(`public page in ${Date.now() - t} ms`);
  const ld = JSON.parse(await c.locator('script[type="application/ld+json"]').textContent());
  console.log("JSON-LD:", ld["@type"], ld.title, ld.hiringOrganization?.name, JSON.stringify(ld.baseSalary?.value));
  await shot(c, "06a-public-job-signed-out");
  await c.getByTestId("public-apply").first().click();
  await c.waitForURL(/\/sign-in\?next=/);
  await shot(c, "06b-sign-in-from-job");
  await c.getByLabel("Email").fill(state.cand2.email);
  const before = emails(state.cand2.email).length;
  await c.getByRole("button", { name: "Email me a code" }).click();
  const mail = await waitEmail(state.cand2.email, before);
  await c.getByLabel("Digit 1 of 6").click();
  await c.keyboard.type(mail.text.match(/\b(\d{6})\b/)[1]);
  await c.waitForURL(/\/jobs\/[^/]+\/apply$/, { timeout: 20000 });
  await c.getByTestId("cannot-apply").waitFor();
  await shot(c, "06c-apply-needs-resume");

  // The resume (real parse).
  await c.goto("/resume");
  t = Date.now();
  await c.getByLabel("Choose a resume file").setInputFiles(path.resolve(import.meta.dirname, "../../../backend/fixtures/resumes/lena-vogel.pdf"));
  await c.getByRole("heading", { name: "Check what we read" }).waitFor({ timeout: 120000 });
  console.log(`parse in ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await c.getByRole("button", { name: "Save profile" }).click();
  await c.getByText("Saved", { exact: true }).waitFor();

  // Tailor for this job (real), accept all, approve.
  await c.goto(`${state.publicPath}/apply`);
  await c.getByTestId("apply-panel").waitFor();
  t = Date.now();
  await c.getByTestId("tailor").click();
  await c.waitForURL(/\/resume\/tailored\//);
  await c.getByRole("button", { name: "Accept all" }).waitFor({ timeout: 180000 });
  console.log(`tailor draft in ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await shot(c, "06d-tailored-draft");
  await c.getByRole("button", { name: "Accept all" }).click();
  await c.getByTestId("approve").click();
  await c.getByTestId("tailoring-review").and(c.locator('[data-status="approved"]')).waitFor({ timeout: 120000 });
  await c.getByTestId("apply-panel").waitFor();
  const panel = c.getByTestId("apply-panel");
  const checked = await panel.locator('input[type="radio"]:checked').getAttribute("value");
  console.log("resume chosen by default:", checked === "primary" ? "primary" : "tailored");
  console.log("CONSENT:", await panel.getByTestId("consent-text").innerText());
  await shot(c, "06e-apply-with-tailored-consent");
  await panel.getByTestId("apply-submit").click();
  await c.getByTestId("applied").waitFor();
  await c.goto("/applications");
  await shot(c, "06f-candidate-applications");

  // The company opens it and downloads the resume.
  await owner.goto(`${state.role}?tab=applications`);
  const app = owner.getByTestId("application").first();
  await app.waitFor();
  console.log("APPLICATION ROW:", (await app.innerText()).replace(/\n/g, " | "));
  await shot(owner, "06g-company-applications");
  await app.getByRole("button", { name: "Open the application" }).click();
  await app.getByTestId("application-contact").waitFor();
  const dl = owner.waitForEvent("download");
  await app.getByTestId("download-resume").click();
  const file = await dl;
  const out = path.join(process.env.GATE_DIR, "downloaded-" + file.suggestedFilename());
  await file.saveAs(out);
  console.log("DOWNLOADED:", file.suggestedFilename(), "->", out);
  state.cand2.resume = out;
  save();
  await shot(owner, "06h-company-application-opened");
}

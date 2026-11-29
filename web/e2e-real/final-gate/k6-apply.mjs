// K6 (candidate C7). The candidate opens the role's public page, tailors the resume for it,
// approves and applies; the company opens the application and downloads the resume sent.
// Paid: delivery.tailor_resume.
import path from "node:path";
export default async function k6({ open, shot, state, save, GATE }) {
  const owner = await open("owner");
  const roleId = state.role.split("/").pop();
  const pub = await (await owner.request.get(`/api/companies/roles/${roleId}/public-page`)).json();
  state.publicPath = pub.path;
  save();
  const c = await open("cand");
  await c.goto(state.publicPath);
  await c.getByTestId("public-job").waitFor();
  await shot(c, "k6a-public-job");
  await c.goto(`${state.publicPath}/apply`);
  await c.getByTestId("apply-panel").waitFor();
  const t = Date.now();
  await c.getByTestId("tailor").click();
  await c.waitForURL(/\/resume\/tailored\//);
  await c.getByRole("button", { name: "Accept all" }).waitFor({ timeout: 180000 });
  console.log(`tailor draft in ${((Date.now() - t) / 1000).toFixed(1)} s`);
  await shot(c, "k6b-tailored-for-hosted-role");
  await c.getByRole("button", { name: "Accept all" }).click();
  await c.getByTestId("approve").click();
  await c.getByTestId("apply-panel").waitFor({ timeout: 120000 });
  const panel = c.getByTestId("apply-panel");
  const checked = await panel.locator('input[type="radio"]:checked').getAttribute("value");
  console.log("resume chosen by default:", checked === "primary" ? "primary" : "tailored");
  console.log("CONSENT:", await panel.getByTestId("consent-text").innerText());
  await shot(c, "k6c-apply-consent");
  await panel.getByTestId("apply-submit").click();
  await c.getByTestId("applied").waitFor();
  await c.goto("/applications");
  await shot(c, "k6d-candidate-applications");

  await owner.goto(`${state.role}?tab=applications`);
  const app = owner.getByTestId("application").first();
  await app.waitFor();
  console.log("APPLICATION ROW:", (await app.innerText()).replace(/\n/g, " | "));
  await app.getByRole("button", { name: "Open the application" }).click();
  await app.getByTestId("application-contact").waitFor();
  const dl = owner.waitForEvent("download");
  await app.getByTestId("download-resume").click();
  const file = await dl;
  const out = path.join(GATE, "downloaded-" + file.suggestedFilename());
  await file.saveAs(out);
  console.log("DOWNLOADED:", file.suggestedFilename());
  await shot(owner, "k6e-company-application-opened");
}

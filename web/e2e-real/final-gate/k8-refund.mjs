// K8. A refund request for the hire inside its window (the hire "resigned" today): shown
// as eligible and waiting for an admin; it appears in the admin's queue.
const today = () => new Date().toISOString().slice(0, 10);
export default async function k8({ open, shot, state }) {
  const owner = await open("owner");
  await owner.goto("/company/hires");
  const hire = owner.locator(`[data-testid="hire"][data-hire="${state.hire1}"]`);
  await hire.getByTestId("refund-open").click();
  const f = hire.getByTestId("refund-form");
  console.log("RULES SHOWN:", await f.locator("p").first().innerText());
  await f.getByLabel("Why they left").selectOption("resigned");
  await f.getByLabel("Their last day").fill(today());
  await f.getByTestId("refund-send").click();
  await hire.getByTestId("refund").first().waitFor();
  console.log("REFUND:", (await hire.getByTestId("refund").first().innerText()).replace(/\n/g, " | "));
  await shot(owner, "k8a-refund-requested");
  const admin = await open("admin");
  await admin.goto("/admin");
  await admin.getByTestId("admin-refund").first().waitFor();
  console.log("ADMIN QUEUE:", (await admin.getByTestId("admin-refund").allInnerTexts()).join(" || ").replace(/\n/g, " "));
  await shot(admin, "k8b-admin-refund-queue");
}

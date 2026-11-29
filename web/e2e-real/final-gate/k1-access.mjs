// K1. A new person asks for company access; an admin approves it in the admin console.
export default async function s1({ open, shot, state, signIn, sql }) {
  const stamp = Date.now().toString(36);
  state.domain = `tarang-${stamp}.in`;
  state.org = `Tarang Learning ${stamp}`;
  state.owner = `meera@${state.domain}`;
  state.colleague = `ravi@${state.domain}`;
  state.admin = `ops-${stamp}@example.com`;

  const owner = await open("owner");
  await signIn(owner, state.owner, "/company");
  const form = owner.getByTestId("access-form");
  await form.getByLabel("Company name").fill(state.org);
  await form.getByLabel("Website domain").fill(state.domain);
  await form.getByLabel(/A note for us/).fill("Learning app for school students in Bengaluru, hiring two frontend engineers.");
  await shot(owner, "k1a-access-request");
  await form.getByRole("button", { name: "Ask for access" }).click();
  await owner.getByTestId("access-pending").waitFor();
  await shot(owner, "k1b-access-pending");

  const admin = await open("admin");
  await signIn(admin, state.admin, "/notifications");
  sql("update users set role = 'admin' where email = %s", state.admin);
  await admin.goto("/admin");
  const row = admin.getByTestId("admin-org").filter({ hasText: state.org });
  await row.waitFor();
  await shot(admin, "k1c-admin-pending");
  await row.getByTestId("approve").click();
  await shot(admin, "k1d-admin-approve-confirm");
  await row.getByTestId("confirm-go").click();
  await admin.getByTestId("admin-org").filter({ hasText: state.org }).waitFor({ state: "detached" });
  const audit = sql("select action from audit_log where action like 'organization.%%' order by created_at desc limit 1");
  console.log("audit:", JSON.stringify(audit));

  await owner.goto("/company");
  await owner.waitForURL(/\/company\/roles$/);
  await shot(owner, "k1e-owner-approved");
}

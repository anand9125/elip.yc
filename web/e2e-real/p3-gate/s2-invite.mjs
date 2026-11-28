// 2. The owner invites a colleague, who joins from the emailed link.
export default async function s2({ open, shot, state, signIn, emails, waitEmail }) {
  const owner = await open("owner");
  await owner.goto("/company/team");
  const invite = owner.getByTestId("invite");
  const before = emails(state.colleague).length;
  await invite.getByLabel("Invite a colleague by email").fill(state.colleague);
  await invite.getByRole("button", { name: "Send invitation" }).click();
  await invite.getByText(`Invitation sent to ${state.colleague}`).waitFor();
  await shot(owner, "02a-invite-sent");
  const mail = await waitEmail(state.colleague, before, (e) => /join\?token=/.test(e.text ?? ""));
  console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text);
  const link = mail.text.match(/(https?:\/\/\S+\/company\/join\?token=[^\s]+)/)[1];
  const path = new URL(link).pathname + new URL(link).search;

  const col = await open("colleague");
  await signIn(col, state.colleague, path);
  await col.waitForURL(/\/company\/join\?token=/);
  await shot(col, "02b-colleague-join");
  await col.getByRole("button", { name: "Join the organization" }).click();
  await col.waitForURL(/\/company\/roles$/);
  await owner.reload();
  await owner.getByTestId("member").nth(1).waitFor();
  await shot(owner, "02c-team-two-members");
}

// C8. The morning digest: run it now for this person (from today's matches, no new search),
// read the email in the inbox, see the bell, and open a match from the email's link.
import { execFileSync } from "node:child_process";
import path from "node:path";
export default async function c8({ open, shot, shotMail, state, emails, waitEmail }) {
  const email = state.cand.email;
  const before = (await emails(email)).length;
  const out = execFileSync("uv", ["run", "python", "-m", "app.delivery.digest", "run", email, "--no-matching", ...(process.env.DIGEST_DATE ? ["--date", process.env.DIGEST_DATE] : [])], {
    cwd: path.resolve(import.meta.dirname, "../../../backend"),
    env: { ...process.env, LOG_LEVEL: "WARNING" },
    encoding: "utf8",
  });
  console.log("DIGEST COMMAND:", out.trim().split("\n").slice(-3).join(" | "));
  const mail = await waitEmail(email, before, (e) => /match/i.test(e.subject ?? ""));
  console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text.slice(0, 2500));
  await shotMail(mail, "c8a-inbox-digest");
  const page = await open("cand");
  await page.goto("/notifications");
  await page.waitForLoadState("networkidle");
  console.log("NOTIFICATIONS:", (await page.locator("main").innerText()).slice(0, 600).replace(/\n/g, " | "));
  await shot(page, "c8b-notifications");
  const link = mail.text.match(/https?:\/\/\S+\/matches\/[0-9a-f-]{36}/);
  if (link) {
    await page.goto(new URL(link[0]).pathname);
    await page.waitForURL(/\/matches\?match=/);
    await page.waitForTimeout(800);
    await shot(page, "c8c-digest-link-opens-match");
  } else console.log("NO MATCH LINK IN THE DIGEST");
}

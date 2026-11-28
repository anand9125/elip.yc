// Step 1: sign in with an emailed code (console sender: the email body in the API log).
import { readFileSync } from "node:fs";
const LOG = process.env.API_LOG;
export const EMAIL = process.env.GATE_EMAIL;

function codes() {
  return readFileSync(LOG, "utf8").split("\n")
    .map((l) => l.replace(/^\[api\] /, ""))
    .filter((l) => l.startsWith("{") && l.includes('"email (console)"') && l.includes(`"${EMAIL}"`))
    .map((l) => JSON.parse(l));
}

export default async function step_s1_sign_in({ page, shot }) {
  await page.goto("/");
  await page.waitForURL(/sign-in/);
  await page.getByLabel("Email").fill(EMAIL);
  await shot("01a-sign-in");
  const before = codes().length;
  await page.getByRole("button", { name: "Email me a code" }).click();
  let mail;
  for (let i = 0; i < 50 && !mail; i++) { mail = codes()[before]; if (!mail) await new Promise((r) => setTimeout(r, 200)); }
  console.log("EMAIL SUBJECT:", mail.subject, "\nEMAIL TEXT:\n" + mail.text);
  await shot("01b-code-sent");
  await page.getByLabel("Digit 1 of 6").click();
  await page.keyboard.type(mail.text.match(/\b(\d{6})\b/)[1]);
  await page.waitForURL((u) => !u.pathname.startsWith("/sign-in"), { timeout: 20000 });
  await page.waitForLoadState("networkidle");
  console.log("landed on", page.url());
  await shot("01c-signed-in-home");
}

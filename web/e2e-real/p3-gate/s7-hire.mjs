// 7. Report a hire for the introduced person: the fee before confirming, the invoice PDF and
// its due date; an admin marks it paid.
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import path from "node:path";

const day = (offset) => {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
};

export default async function s7({ open, shot, state, save }) {
  const owner = await open("owner");
  await owner.goto("/company/introductions");
  await owner.getByTestId("report-hire-link").first().click();
  await owner.waitForURL(/\/company\/hires\?introduction=/);
  await owner.getByTestId("terms").locator("summary").click();
  const form = owner.getByTestId("report-hire");
  const select = form.locator("select").first();
  const value = await select.locator("option", { hasText: state.cand1.name }).first().getAttribute("value");
  await select.selectOption(value);
  console.log("hiring:", await form.locator("select").first().locator("option:checked").innerText());
  await form.getByLabel("Offer signed on").fill(day(0));
  await form.getByLabel("Start date").fill(day(0));
  await form.getByLabel("First-year base salary").fill("4800000");
  await form.getByLabel("Currency").fill("INR");
  await form.getByTestId("check-fee").click();
  const preview = owner.getByTestId("fee-preview");
  await preview.waitFor();
  console.log("PREVIEW:\n" + (await preview.innerText()));
  await shot(owner, process.env.P + "07a-fee-before-confirming");
  await owner.getByTestId("confirm-hire").click();
  const hire = owner.getByTestId("hire").filter({ hasText: state.cand1.name }).first();
  await hire.getByTestId("invoice").waitFor();
  state.hire1 = await owner.getByTestId("hire").filter({ hasText: state.cand1.name }).first().getAttribute("data-hire");
  save();
  console.log("HIRE:", (await hire.innerText()).replace(/\n/g, " | "));
  await shot(owner, process.env.P + "07b-hire-invoiced");

  const pdf = await owner.request.get(`/api/companies/hires/${state.hire1}/invoice.pdf`);
  const file = path.join(process.env.GATE_DIR, "invoice.pdf");
  writeFileSync(file, await pdf.body());
  const text = JSON.parse(
    execFileSync("uv", ["run", "python", path.resolve(import.meta.dirname, "../../e2e/helpers/pdf_text.py"), file], {
      cwd: path.resolve(import.meta.dirname, "../../../backend"),
      encoding: "utf8",
    }).trim().split("\n").pop(),
  ).text;
  console.log("INVOICE PDF TEXT:\n" + text);
  writeFileSync(path.join(process.env.GATE_DIR, "invoice.txt"), text);

  const admin = await open("admin");
  await admin.goto("/admin");
  const row = admin.locator(`[data-testid="admin-hire"][data-hire="${state.hire1}"]`);
  await row.waitFor();
  await row.getByTestId("mark-paid").click();
  await shot(admin, process.env.P + "07c-admin-mark-paid-confirm");
  await row.getByTestId("confirm-go").click();
  await row.getByTestId("admin-hire-status").filter({ hasText: "Paid" }).waitFor();
  await owner.reload();
  console.log("AFTER PAID:", (await hire.getByTestId("hire-status").innerText()), "|", await owner.getByTestId("balance").innerText());
  await shot(owner, process.env.P + "07d-hire-paid-balance");
}

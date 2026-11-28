// 8. A refund request inside the window (eligible) and one outside it (refused with the reason).
// Inside: Asha's hire started today and she "resigned" today.
// Outside: every hire in this walk started today, so a leaving date after the 3-month window
// cannot exist yet. SIMULATED TIME: Lena's hire is moved back on the database (start 125 days
// ago, refund window end recomputed by the same rule) before her refund request is filed.
const day = (offset) => {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
};

export default async function s8({ open, shot, state, sql }) {
  const owner = await open("owner");
  await owner.goto("/company/hires");
  const asha = owner.locator(`[data-testid="hire"][data-hire="${state.hire1}"]`);
  await asha.getByTestId("refund-open").click();
  let f = asha.getByTestId("refund-form");
  console.log("RULES SHOWN:", await f.locator("p").first().innerText());
  await f.getByLabel("Why they left").selectOption("resigned");
  await f.getByLabel("Their last day").fill(day(0));
  await f.getByTestId("refund-send").click();
  await asha.getByTestId("refund").first().waitFor();
  console.log("INSIDE:", (await asha.getByTestId("refund").first().innerText()).replace(/\n/g, " | "));

  const [[lenaHire, start]] = sql(
    "select h.id, h.start_date from hires h where h.organization_id = (select organization_id from hires where id = %s) and h.id <> %s",
    state.hire1,
    state.hire1,
  );
  const s = day(-125);
  const end = sql("select (%s::date + interval '3 months')::date", s)[0][0];
  sql("update hires set offer_signed_date = %s, start_date = %s, refund_deadline = %s where id = %s", day(-130), s, end, lenaHire);
  console.log(`SIMULATED: Lena's hire ${lenaHire} start ${start} -> ${s}; refund window ends ${end}`);
  await owner.reload();
  const lena = owner.locator(`[data-testid="hire"][data-hire="${lenaHire}"]`);
  await lena.getByTestId("refund-open").click();
  f = lena.getByTestId("refund-form");
  await f.getByLabel("Why they left").selectOption("resigned");
  await f.getByLabel("Their last day").fill(day(-20));
  await f.getByTestId("refund-send").click();
  await lena.getByTestId("refund").first().waitFor();
  console.log("OUTSIDE:", (await lena.getByTestId("refund").first().innerText()).replace(/\n/g, " | "));
  await shot(owner, "08a-refunds");

  const admin = await open("admin");
  await admin.goto("/admin");
  await admin.getByTestId("admin-refund").first().waitFor();
  console.log("ADMIN QUEUE:", (await admin.getByTestId("admin-refund").allInnerTexts()).join(" || ").replace(/\n/g, " "));
  await shot(admin, "08b-admin-refund-queue");
}

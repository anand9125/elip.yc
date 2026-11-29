// C5. A change of mind in chat, then a new search: matches change. Paid: agent.turn, match.judge.
export default async function c5({ open, shot, state, say, sql }) {
  const page = await open("cand");
  await page.goto(state.cand.conv);
  await page.waitForLoadState("networkidle");
  const before = JSON.stringify(sql("select kind, dimension, operator, value from preferences where profile_id = %s and closed_at is null and active order by created_at", state.cand.pid));
  await say(page, "My plans changed: I am moving to Bengaluru next month, so hybrid in Bengaluru is fine now too. But to be clear, I will not work on site five days a week.");
  await shot(page, "c5a-change-of-mind");
  await page.waitForTimeout(1500);
  console.log("PREFS BEFORE:", before);
  console.log("PREFS AFTER:", JSON.stringify(sql("select kind, dimension, operator, value from preferences where profile_id = %s and closed_at is null and active order by created_at", state.cand.pid)));
  await say(page, "Please search again with that.");
  await shot(page, "c5b-search-again");
}

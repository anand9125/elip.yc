import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { DIGEST_TERMS, FEE_TERMS, INTRO_TERMS } from "./terms";

const backend = path.resolve(__dirname, "../../../../backend/app");
const read = (rel: string) => readFileSync(path.join(backend, rel), "utf8");

/** The default of `name` in a pydantic settings class: `name: int = 14` or `Field(default=3, ...)`. */
function setting(source: string, name: string): string {
  const m = source.match(new RegExp(`^\\s+${name}: \\w+ = (?:Field\\(default=)?([^,)\\s#]+)`, "m"));
  if (!m) throw new Error(`no setting ${name}`);
  return m[1]!.replace(/^Decimal\("(.*)"$/, "$1");
}

describe("marketing terms match the backend settings", () => {
  it("fees", () => {
    const s = read("companies/hires/terms.py");
    expect(Number(setting(s, "fee_rate")) * 100).toBeCloseTo(FEE_TERMS.feePercent);
    expect(Number(setting(s, "invoice_due_days"))).toBe(FEE_TERMS.invoiceDueDays);
    expect(Number(setting(s, "refund_window_months"))).toBe(FEE_TERMS.refundWindowMonths);
    expect(Number(setting(s, "refund_report_days"))).toBe(FEE_TERMS.refundReportDays);
    expect(Number(setting(s, "prior_contact_months"))).toBe(FEE_TERMS.priorContactMonths);
    expect(Number(setting(s, "claim_window_business_days"))).toBe(FEE_TERMS.claimWindowBusinessDays);
    expect(Number(setting(s, "introduction_validity_months"))).toBe(FEE_TERMS.introductionValidityMonths);
    expect(Number(setting(s, "hire_report_days"))).toBe(FEE_TERMS.hireReportDays);
  });
  it("introductions", () => {
    const s = read("companies/intros/config.py");
    expect(Number(setting(s, "expiry_days"))).toBe(INTRO_TERMS.expiryDays);
    expect(Number(setting(s, "max_open_per_org"))).toBe(INTRO_TERMS.maxOpenPerOrg);
    expect(Number(setting(s, "max_open_per_role"))).toBe(INTRO_TERMS.maxOpenPerRole);
    expect(Number(setting(s, "max_per_person_per_org"))).toBe(INTRO_TERMS.maxPerPersonPerOrg);
    expect(Number(setting(s, "per_person_window_days"))).toBe(INTRO_TERMS.perPersonWindowDays);
  });
  it("digest", () => {
    const s = read("delivery/digest/config.py");
    expect(Number(setting(s, "max_matches"))).toBe(DIGEST_TERMS.maxMatches);
    expect(Number(setting(s, "default_hour"))).toBe(DIGEST_TERMS.hour);
  });
});

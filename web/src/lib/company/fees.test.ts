import { describe, expect, it } from "vitest";

import { formatDate } from "@/lib/format";

import { addBusinessDays, claimDeadline, feeSteps, money, percent } from "./fees";

describe("fees", () => {
  it("formats money and the rate", () => {
    expect(money(185000, "INR")).toBe("INR 185,000");
    expect(percent(0.1)).toBe("10%");
  });

  it("counts working days like the backend (Fri 6 Nov + 10 -> Fri 20 Nov)", () => {
    expect(addBusinessDays("2026-11-06", 10)).toBe("2026-11-20");
    expect(addBusinessDays("2026-11-27", 1)).toBe("2026-11-30"); // Friday -> Monday
    expect(claimDeadline("2026-11-06", { claim_window_business_days: 10 })).toBe("2026-11-20");
  });

  it("explains an invoiced fee step by step", () => {
    const steps = feeSteps(
      {
        fee_amount: 185000,
        currency: "INR",
        base_salary: 1850000,
        fee_rate: 0.1,
        status: "invoiced",
        closed_reason: null,
        introduced_on: "2026-10-01",
        invoice_due_date: "2026-12-04",
        refund_deadline: "2027-03-01",
        reported_late: false,
      },
      { invoice_due_days: 14, refund_window_months: 3 },
    );
    expect(steps[0]).toBe("10% of the first-year base salary of INR 1,850,000 = INR 185,000.");
    expect(steps.join(" ")).toContain(`Due ${formatDate("2026-12-04")}: 14 days after the offer was signed.`);
    expect(steps.join(" ")).toContain(`on or before ${formatDate("2027-03-01")} (3 months from the start date)`);
  });

  it("says why there is no fee", () => {
    const steps = feeSteps(
      {
        fee_amount: 0,
        currency: "USD",
        base_salary: 1,
        fee_rate: 0.1,
        status: "void",
        closed_reason: "No introduction in the 12 months before the offer was signed.",
        introduced_on: null,
        invoice_due_date: null,
        refund_deadline: null,
        reported_late: false,
      },
      { invoice_due_days: 14, refund_window_months: 3 },
    );
    expect(steps[0]).toContain("No introduction in the 12 months");
  });
});

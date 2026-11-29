/**
 * Pure rules for the Hires and fees screen (P3-S8). The backend works the fee
 * out (`POST /api/companies/hires/preview`); these only say it plainly and work
 * out the claim deadline shown next to each introduction, by the same rule as
 * `backend/app/companies/hires/terms.py` (working days, Monday to Friday).
 */
import type { Schemas } from "@/lib/api/client";
import { formatDate } from "@/lib/format";

export type Terms = Schemas["TermsOut"];
export type Preview = Schemas["PreviewOut"];
export type Hire = Schemas["HireOut"];

/** `INR 185,000`. Whole units; the currency code first so it reads the same everywhere. */
export function money(amount: number, currency: string): string {
  return `${currency} ${Math.round(amount).toLocaleString("en-US")}`;
}

export function percent(rate: number): string {
  return `${Math.round(rate * 1000) / 10}%`;
}

/** `2026-12-04` -> a Date at noon UTC (no time-zone drift on the day). */
function day(iso: string): Date {
  return new Date(`${iso.slice(0, 10)}T12:00:00Z`);
}

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/** `days` working days (Mon–Fri) after `start`. Holidays are not counted out. */
export function addBusinessDays(start: string, days: number): string {
  const d = day(start);
  let left = days;
  while (left > 0) {
    d.setUTCDate(d.getUTCDate() + 1);
    const w = d.getUTCDay();
    if (w !== 0 && w !== 6) left--;
  }
  return iso(d);
}

/** The last day a prior-contact claim may be filed for an introduction made on `introducedOn`. */
export function claimDeadline(introducedOn: string, terms: Pick<Terms, "claim_window_business_days">): string {
  return addBusinessDays(introducedOn, terms.claim_window_business_days);
}

/** Today as `YYYY-MM-DD` in UTC (the backend's clock). */
export function todayIso(now: Date = new Date()): string {
  return iso(now);
}

/** How the fee was worked out, in one line per step. */
export function feeSteps(p: Preview, terms: Pick<Terms, "invoice_due_days" | "refund_window_months">): string[] {
  if (p.status === "void")
    return [
      // The backend's reason names the dates, e.g. an offer signed before the introduction.
      p.closed_reason ?? "No introduction counts for this hire.",
      "Nothing is invoiced. Confirming still records the hire, so the dates can be checked later.",
    ];
  if (p.status === "waived_prior_contact")
    return [p.closed_reason ?? "An accepted prior-contact claim waives the fee.", "Nothing is invoiced. Confirming records the hire."];
  const steps = [
    `${percent(p.fee_rate)} of the first-year base salary of ${money(p.base_salary, p.currency)} = ${money(p.fee_amount, p.currency)}.`,
    "Base salary only: bonus, equity and allowances are not counted. No tax is added.",
  ];
  if (p.invoice_due_date) steps.push(`Due ${formatDate(p.invoice_due_date)}: ${terms.invoice_due_days} days after the offer was signed.`);
  if (p.refund_deadline)
    steps.push(
      `Full refund if they resign or are let go for performance or conduct on or before ${formatDate(p.refund_deadline)} (${terms.refund_window_months} months from the start date).`,
    );
  if (p.reported_late) steps.push("This is reported late (more than 30 days after the offer was signed). It is still accepted.");
  return steps;
}

/** The preview's heading: the fee, or plainly that none is due. */
export function feeHeading(p: Pick<Preview, "status" | "fee_amount" | "currency">): string {
  if (p.status === "void" || p.status === "waived_prior_contact" || p.fee_amount === 0) return "No fee is due for this hire";
  return `Fee: ${money(p.fee_amount, p.currency)}`;
}

export const HIRE_STATUS_LABEL: Record<string, string> = {
  reported: "Reported",
  invoiced: "Invoiced",
  paid: "Paid",
  refunded: "Refunded",
  waived_prior_contact: "Fee waived (prior contact)",
  void: "No fee",
};

export const REFUND_REASONS: Array<{ value: string; label: string }> = [
  { value: "resigned", label: "They resigned" },
  { value: "performance", label: "Let go for performance" },
  { value: "conduct", label: "Let go for conduct" },
  { value: "laid_off", label: "Laid off (role cut)" },
  { value: "mutual", label: "Left by mutual agreement" },
  { value: "other", label: "Another reason" },
];

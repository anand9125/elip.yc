/**
 * The money and introduction terms the marketing pages state. Each value is
 * the default of a backend setting, and `terms.test.ts` reads those backend
 * files and fails if any of them drifts:
 * - fees: `backend/app/companies/hires/terms.py` (`HireTerms`, prefix HIRES_)
 * - introductions: `backend/app/companies/intros/config.py` (prefix INTRO_)
 * - digest size: `backend/app/delivery/digest/config.py`
 */
export const FEE_TERMS = {
  feePercent: 10,
  invoiceDueDays: 14,
  refundWindowMonths: 3,
  refundReportDays: 14,
  priorContactMonths: 6,
  claimWindowBusinessDays: 10,
  introductionValidityMonths: 12,
  hireReportDays: 30,
} as const;

export const INTRO_TERMS = {
  expiryDays: 14,
  maxOpenPerOrg: 50,
  maxOpenPerRole: 20,
  maxPerPersonPerOrg: 2,
  perPersonWindowDays: 90,
} as const;

export const DIGEST_TERMS = {
  maxMatches: 3,
  hour: 7,
} as const;

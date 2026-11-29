/** Labels for the API's controlled vocabularies (backend/app/contracts/enums.py). */
import type { Schemas } from "@/lib/api/client";

export type Dimension = Schemas["PreferenceDimension"];
export type Kind = Schemas["PreferenceKind"];

export const WORK_MODES = ["remote", "hybrid", "onsite"] as const;
export const SENIORITIES = ["intern", "entry", "mid", "senior", "staff", "manager", "director", "executive"] as const;
export const ROLE_TYPES = [
  "engineering", "data", "design", "product", "sales", "marketing", "operations",
  "customer_success", "finance", "people", "legal", "research", "other",
] as const;
export const COMPANY_SIZES = ["1-10", "11-50", "51-200", "201-1000", "1001-5000", "5001+"] as const;
export const INDUSTRIES = [
  "ai", "fintech", "developer_tools", "data_infrastructure", "saas", "productivity", "ecommerce",
  "marketplace", "consumer", "social", "media", "gaming", "healthcare", "biotech", "education",
  "security", "crypto", "hardware", "automotive", "aerospace", "climate", "logistics", "travel",
  "real_estate", "hr_tech", "legal_tech", "government", "telecom", "other",
] as const;
export const CURRENCIES = ["INR", "USD", "EUR", "GBP", "SGD", "BRL", "NGN", "CAD", "AUD"] as const;

export const DIMENSIONS: Array<{ value: Dimension; label: string }> = [
  { value: "work_mode", label: "Work mode" },
  { value: "location", label: "Location" },
  { value: "industry", label: "Industry" },
  { value: "seniority", label: "Seniority" },
  { value: "salary", label: "Salary" },
  { value: "role_type", label: "Role type" },
  { value: "company_size", label: "Company size" },
  { value: "other", label: "Other" },
];

const SPECIAL: Record<string, string> = {
  ai: "AI", saas: "SaaS", hr_tech: "HR tech", legal_tech: "Legal tech", ecommerce: "E-commerce",
  onsite: "On-site", strong_fit: "Strong fit", ready: "Ready to apply", interview: "Interview", offer: "Offer", closed: "Closed", not_for_me: "Not for me", customer_success: "Customer success",
};

/** "developer_tools" -> "Developer tools". */
export function label(value: string | null | undefined): string {
  if (!value) return "";
  if (SPECIAL[value]) return SPECIAL[value];
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function dimensionLabel(value: string): string {
  return DIMENSIONS.find((d) => d.value === value)?.label ?? label(value);
}

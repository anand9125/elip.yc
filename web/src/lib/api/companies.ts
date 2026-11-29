/**
 * Types and the pure rules for the company side (P3-S7): access states, role
 * lifecycle, shortlist and introduction states, and the team rules. Kept out
 * of the components so they are unit-tested.
 */
import { quotaMessage, type Schemas } from "./client";

export type CompanyMe = Schemas["MeOut"];
export type Organization = Schemas["OrganizationOut"];
export type Member = Schemas["MemberOut"];
export type Invitation = Schemas["InvitationOut"];
export type RoleView = Schemas["RoleView"];
export type RoleFields = Schemas["RoleFields"];
export type RoleStatus = Schemas["RoleStatus"];
export type ShortlistView = Schemas["ShortlistView"];
export type ShortlistEntry = Schemas["ShortlistEntry"];
export type CompanyIntroduction = Schemas["CompanyIntroduction"];
export type CandidateIntroduction = Schemas["CandidateIntroduction"];
export type RespondPreview = Schemas["RespondPreview"];

export type OrgState = Organization["state"];

/** Where the company side starts for this person. */
export type AccessStage = "none" | "pending" | "rejected" | "closed" | "approved";

export function accessStage(me: CompanyMe | null | undefined): AccessStage {
  if (!me?.membership || !me.organization) return "none";
  return me.organization.state;
}

export function isApproved(me: CompanyMe | null | undefined): boolean {
  return accessStage(me) === "approved";
}

// --- roles ---------------------------------------------------------------------------

export const EMPLOYMENT_TYPES = ["full_time", "part_time", "contract", "internship", "temporary"] as const;

export const ROLE_STATUS_LABEL: Record<RoleStatus, string> = {
  draft: "Draft",
  open: "Open",
  paused: "Paused",
  closed: "Closed",
};

export type RoleAction = "publish" | "pause" | "close";

export type RoleActionInfo = {
  action: RoleAction;
  label: string;
  /** What happens, said before it happens. */
  explain: string;
  confirm: string;
  destructive?: boolean;
};

const PUBLISH: RoleActionInfo = {
  action: "publish",
  label: "Publish",
  explain:
    "Publishing makes the role live. We start looking for people who fit and build a shortlist for you, " +
    "and people looking for this kind of work can see the role. Nobody is contacted until you ask for an introduction.",
  confirm: "Publish role",
};
const REOPEN: RoleActionInfo = {
  ...PUBLISH,
  label: "Reopen",
  explain: "Reopening makes the role live again and refreshes the shortlist. Nobody is contacted until you ask.",
  confirm: "Reopen role",
};
const PAUSE: RoleActionInfo = {
  action: "pause",
  label: "Pause",
  explain:
    "Pausing takes the role off the market for now: no new people are added to the shortlist and candidates stop seeing it. " +
    "Introductions already requested stay as they are. You can reopen it later.",
  confirm: "Pause role",
};
const CLOSE: RoleActionInfo = {
  action: "close",
  label: "Close",
  explain:
    "Closing ends the role for good: it leaves the market, the shortlist stops, and it cannot be reopened. " +
    "Introductions already accepted stay in Introductions.",
  confirm: "Close role",
  destructive: true,
};

/** The lifecycle actions open to a role in this status, in display order. */
export function roleActions(status: RoleStatus): RoleActionInfo[] {
  switch (status) {
    case "draft":
      return [PUBLISH];
    case "open":
      return [PAUSE, CLOSE];
    case "paused":
      return [REOPEN, CLOSE];
    case "closed":
      return [];
  }
}

/** "Unknown" for anything the product could not find in the description. */
export function orUnknown(value: string | number | null | undefined | string[]): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "Unknown";
  if (value === null || value === undefined || value === "") return "Unknown";
  return String(value);
}

/** "Bengaluru, Pune ,," -> ["Bengaluru", "Pune"]. */
export function parseList(text: string): string[] {
  return text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

/** A whole number or null; "" and nonsense are null. */
export function parseAmount(text: string): number | null {
  const clean = text.replace(/[\s,_]/g, "");
  if (!clean) return null;
  const n = Number(clean);
  return Number.isFinite(n) && n >= 0 ? Math.round(n) : null;
}

export function salaryText(f: Pick<RoleFields, "salary_min" | "salary_max" | "salary_currency">): string {
  const cur = f.salary_currency ?? "";
  const fmt = (n: number) => n.toLocaleString("en");
  const min = f.salary_min ?? null;
  const max = f.salary_max ?? null;
  if (min === null && max === null) return "Unknown";
  if (min !== null && max !== null) return `${cur} ${fmt(min)} – ${fmt(max)}`.trim();
  if (min !== null) return `From ${cur} ${fmt(min)}`.replace("  ", " ");
  return `Up to ${cur} ${fmt(max as number)}`.replace("  ", " ");
}

// --- shortlist -----------------------------------------------------------------------

/** Still building: keep asking. */
export function isBuilding(status: ShortlistView["status"]): boolean {
  return status === "queued" || status === "running";
}

export const FIT_LABEL: Record<NonNullable<ShortlistEntry["label"]>, string> = {
  strong_fit: "Strong fit",
  fit: "Fit",
  stretch: "Stretch",
};

/** The anonymous header line: headline, seniority, location. Never a name. */
export function anonymousHeader(p: ShortlistEntry["profile"]): { title: string; meta: string } {
  const title = p.headline || p.current_title || "Candidate";
  const seniority = p.seniority ? p.seniority.charAt(0).toUpperCase() + p.seniority.slice(1) : null;
  const years = p.years_experience != null ? `${Math.round(p.years_experience)} yrs` : null;
  const meta = [seniority, years, p.location].filter(Boolean).join(" · ");
  return { title, meta };
}

/**
 * Shortlist entries that read the same to a company (same headline, level,
 * rounded years and fit label) are near-identical people: the company sees
 * the first, and the rest fold under it (L4). Order is kept; each group
 * starts at its first member's place.
 */
export function groupSimilar<T extends Pick<ShortlistEntry, "profile" | "label">>(entries: T[]): T[][] {
  const groups = new Map<string, T[]>();
  const order: T[][] = [];
  for (const e of entries) {
    const p = e.profile;
    const key = [
      (p.headline || p.current_title || "").trim().toLowerCase().replace(/\s+/g, " "),
      p.seniority ?? "",
      p.years_experience != null ? Math.round(p.years_experience) : "",
      e.label ?? "",
    ].join("|");
    const group = groups.get(key);
    if (group && key.split("|")[0]) group.push(e);
    else {
      const fresh = [e];
      groups.set(key, fresh);
      order.push(fresh);
    }
  }
  return order;
}

// --- introductions --------------------------------------------------------------------

export type IntroState = CompanyIntroduction["status"];

export const INTRO_STATE_LABEL: Record<IntroState, string> = {
  requested: "Introduction requested",
  accepted: "Accepted",
  declined: "Declined",
  no_reply: "Expired, no reply",
};

/** The most recent introduction per person, so a shortlist card can say where it stands. */
export function latestIntroByProfile(intros: CompanyIntroduction[]): Map<string, CompanyIntroduction> {
  const out = new Map<string, CompanyIntroduction>();
  for (const intro of intros) {
    if (!intro.profile_id) continue;
    const seen = out.get(intro.profile_id);
    if (!seen || seen.requested_at < intro.requested_at) out.set(intro.profile_id, intro);
  }
  return out;
}

/** A new request is possible when there is none, or the last one ended without a yes. */
export function canRequestIntro(latest: CompanyIntroduction | undefined): boolean {
  return !latest;
}

export const CANDIDATE_STATE_LABEL: Record<string, string> = {
  requested: "Waiting for your answer",
  accepted: "You said yes",
  declined: "You said no",
  expired: "Expired",
};

// --- team ----------------------------------------------------------------------------

export type MemberRule = { disabled: boolean; reason: string | null };

export const LAST_OWNER_REASON =
  "This is the only owner. Make someone else an owner first: an organization always needs one.";

function isLastOwner(member: Member, members: Member[]): boolean {
  return member.role === "owner" && members.filter((m) => m.role === "owner").length <= 1;
}

/** Changing a member's role: owners only, and never the last owner down to member. */
export function changeRoleRule(member: Member, members: Member[], myRole: string): MemberRule {
  if (myRole !== "owner") return { disabled: true, reason: "Only owners can change roles." };
  if (isLastOwner(member, members)) return { disabled: true, reason: LAST_OWNER_REASON };
  return { disabled: false, reason: null };
}

/** Removing a member (or leaving): owners remove anyone, members only leave; never the last owner. */
export function removeRule(member: Member, members: Member[], myRole: string, myId: string): MemberRule {
  const self = member.user_id === myId;
  if (!self && myRole !== "owner") return { disabled: true, reason: "Only owners can remove people." };
  if (isLastOwner(member, members)) return { disabled: true, reason: LAST_OWNER_REASON };
  return { disabled: false, reason: null };
}

const ERROR_MESSAGES: Record<string, string> = {
  domain_taken: "An organization with that domain already exists. Ask its owner to invite you.",
  already_member: "You already belong to an organization.",
  bad_domain: "Enter the company's website domain, like acme.com.",
  email_outside_domain: "Invitations go to addresses at your company's domain.",
  invitation_invalid: "This invitation link is not valid. Ask for a new one.",
  invitation_used: "This invitation was already used.",
  invitation_expired: "This invitation has expired. Ask for a new one.",
  invitation_wrong_email: "This invitation is for another address. Sign in with the address it was sent to.",
  last_owner: LAST_OWNER_REASON,
  not_available: "This person is no longer available.",
  not_shortlisted: "This person is no longer on the shortlist.",
  already_requested: "An introduction is already waiting for their answer.",
  already_decided: "This request was already answered.",
  expired: "This request has expired.",
  token_expired: "This link has expired.",
  invalid_token: "This link is not valid.",
  withdrawn: "This request was withdrawn.",
};

/** A friendly message for an API error code, else the API's own message. */
export function companyError(error: unknown, fallback = "Something went wrong. Try again."): string {
  const body = (error as { error?: { code?: string; message?: string } } | null)?.error;
  const quota = quotaMessage(body?.code);
  if (quota) return quota;
  if (body?.code && ERROR_MESSAGES[body.code]) return ERROR_MESSAGES[body.code] as string;
  return body?.message || fallback;
}

/** 'Claim [profile: "quote"]' -> the claim and where it comes from, worded for the company. */
export function citedForCompany(text: string): { claim: string; from: string | null } {
  const m = text.match(/^(.*?)\s*\[(profile|preference|job): "(.*)"\]\s*$/s);
  if (!m) return { claim: text, from: null };
  const source = m[2] === "job" ? "your role" : m[2] === "profile" ? "their profile" : "what they told us";
  return { claim: m[1] as string, from: `From ${source}: “${m[3]}”` };
}

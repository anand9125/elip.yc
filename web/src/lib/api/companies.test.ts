import { describe, expect, it } from "vitest";

import { navFor, phoneItems, sideFor } from "@/components/shell/nav";

import {
  accessStage,
  anonymousHeader,
  changeRoleRule,
  citedForCompany,
  companyError,
  groupSimilar,
  LAST_OWNER_REASON,
  latestIntroByProfile,
  orUnknown,
  parseAmount,
  parseList,
  removeRule,
  roleActions,
  salaryText,
  type CompanyIntroduction,
  type CompanyMe,
  type Member,
} from "./companies";

const org = (state: "pending" | "approved" | "rejected" | "closed"): CompanyMe => ({
  instant_access: false,
  membership: { organization_id: "o1", role: "owner", access: state === "approved" ? "approved" : "pending" },
  organization: {
    id: "o1",
    name: "Acme",
    domain: "acme.com",
    description: null,
    state,
    access: state === "approved" ? "approved" : "pending",
    decision_reason: null,
    created_at: "2026-11-01T00:00:00Z",
  },
});

describe("access", () => {
  it("routes by the organization's state", () => {
    expect(accessStage(null)).toBe("none");
    expect(accessStage({ membership: null, organization: null, instant_access: false })).toBe("none");
    for (const s of ["pending", "approved", "rejected", "closed"] as const) expect(accessStage(org(s))).toBe(s);
  });

  it("shows company navigation only on company pages of an approved member", () => {
    expect(sideFor("/company/roles/1")).toBe("company");
    expect(sideFor("/companyx")).toBe("candidate");
    expect(sideFor("/chat")).toBe("candidate");
    expect(navFor("/company/roles", true).map((i) => i.label)).toEqual(["Chat", "Roles", "Introductions", "Hires and fees", "Team", "Company profile"]);
    expect(phoneItems(navFor("/company/roles", true))).toHaveLength(5);
    expect(phoneItems(navFor("/chat", false))).toHaveLength(4);
    expect(navFor("/company", false).map((i) => i.label)).toContain("Resume");
    expect(navFor("/chat", true).map((i) => i.label)).toContain("Tracker");
  });
});

describe("roles", () => {
  it("offers the right lifecycle actions, each explained", () => {
    expect(roleActions("draft").map((a) => a.action)).toEqual(["publish"]);
    expect(roleActions("open").map((a) => a.action)).toEqual(["pause", "close"]);
    expect(roleActions("paused").map((a) => a.label)).toEqual(["Reopen", "Close"]);
    expect(roleActions("closed")).toEqual([]);
    for (const a of [...roleActions("draft"), ...roleActions("open"), ...roleActions("paused")]) expect(a.explain.length).toBeGreaterThan(40);
    expect(roleActions("open").find((a) => a.action === "close")?.explain).toMatch(/cannot be reopened/);
  });

  it("says Unknown for anything missing", () => {
    expect(orUnknown(null)).toBe("Unknown");
    expect(orUnknown("")).toBe("Unknown");
    expect(orUnknown([])).toBe("Unknown");
    expect(orUnknown(["Pune", "Goa"])).toBe("Pune, Goa");
    expect(salaryText({ salary_min: null, salary_max: null, salary_currency: null })).toBe("Unknown");
    expect(salaryText({ salary_min: 4000000, salary_max: 5500000, salary_currency: "INR" })).toBe("INR 4,000,000 – 5,500,000");
    expect(salaryText({ salary_min: 100, salary_max: null, salary_currency: "USD" })).toBe("From USD 100");
    expect(salaryText({ salary_min: null, salary_max: 9, salary_currency: null })).toBe("Up to 9");
  });

  it("parses lists and amounts from the edit form", () => {
    expect(parseList(" Bengaluru, Pune ,, ")).toEqual(["Bengaluru", "Pune"]);
    expect(parseAmount("40,00,000")).toBe(4000000);
    expect(parseAmount("")).toBeNull();
    expect(parseAmount("lots")).toBeNull();
    expect(parseAmount("-5")).toBeNull();
  });
});

const intro = (id: string, profile: string | null, status: CompanyIntroduction["status"], at: string): CompanyIntroduction => ({
  id,
  role_id: "r1",
  profile_id: profile,
  status,
  requested_at: at,
  expires_at: null,
  decided_at: null,
  introduced_at: null,
  note: null,
  profile: null,
  contact: null,
});

describe("shortlist and introductions", () => {
  it("keeps the newest introduction per person", () => {
    const m = latestIntroByProfile([
      intro("a", "p1", "declined", "2026-11-01T00:00:00Z"),
      intro("b", "p1", "requested", "2026-11-05T00:00:00Z"),
      intro("c", "p2", "accepted", "2026-11-02T00:00:00Z"),
      intro("d", null, "accepted", "2026-11-09T00:00:00Z"),
    ]);
    expect(m.get("p1")?.id).toBe("b");
    expect(m.get("p2")?.status).toBe("accepted");
    expect(m.size).toBe(2);
  });

  it("builds an anonymous header: headline, seniority, years, location; never a name", () => {
    const h = anonymousHeader({
      id: "p",
      headline: "Backend engineer",
      seniority: "senior",
      years_experience: 7.6,
      location: "Pune",
      current_title: null,
    } as never);
    expect(h).toEqual({ title: "Backend engineer", meta: "Senior · 8 yrs · Pune" });
    expect(anonymousHeader({ id: "p" } as never).title).toBe("Candidate");
  });
});

const member = (id: string, role: "owner" | "member"): Member => ({ user_id: id, email: `${id}@acme.com`, role, joined_at: "2026-11-01T00:00:00Z" });

describe("near-identical shortlist people", () => {
  const entry = (id: string, headline: string, years: number, label: "strong_fit" | "fit" = "fit") => ({
    profile: { id, headline, current_title: null, seniority: "senior", years_experience: years, location: null },
    label,
  });
  it("folds people with the same headline, level, years and label, keeping order", () => {
    const groups = groupSimilar([
      entry("a", "Backend engineer", 6.2),
      entry("b", "Data engineer", 4),
      entry("c", "backend  Engineer", 5.8),
      entry("d", "Backend engineer", 6, "strong_fit"),
    ] as never[]);
    expect(groups.map((g) => g.map((e: { profile: { id: string } }) => e.profile.id))).toEqual([["a", "c"], ["b"], ["d"]]);
  });
  it("never folds people with no headline", () => {
    expect(groupSimilar([entry("a", "", 3), entry("b", "", 3)] as never[])).toHaveLength(2);
  });
});

describe("team rules", () => {
  const solo = [member("me", "owner"), member("bo", "member")];
  it("never lets the last owner be demoted or removed, and says why", () => {
    expect(changeRoleRule(solo[0] as Member, solo, "owner")).toEqual({ disabled: true, reason: LAST_OWNER_REASON });
    expect(removeRule(solo[0] as Member, solo, "owner", "me")).toEqual({ disabled: true, reason: LAST_OWNER_REASON });
    expect(changeRoleRule(solo[1] as Member, solo, "owner").disabled).toBe(false);
    expect(removeRule(solo[1] as Member, solo, "owner", "me").disabled).toBe(false);
  });

  it("allows it once there is a second owner", () => {
    const two = [member("me", "owner"), member("bo", "owner")];
    expect(changeRoleRule(two[0] as Member, two, "owner").disabled).toBe(false);
    expect(removeRule(two[0] as Member, two, "owner", "me").disabled).toBe(false);
  });

  it("lets a member leave but not remove others or change roles", () => {
    expect(removeRule(solo[1] as Member, solo, "member", "bo").disabled).toBe(false);
    expect(removeRule(solo[0] as Member, solo, "member", "bo").reason).toMatch(/Only owners/);
    expect(changeRoleRule(solo[1] as Member, solo, "member").reason).toMatch(/Only owners/);
  });
});

describe("errors", () => {
  it("maps API codes to plain words", () => {
    expect(companyError({ error: { code: "domain_taken", message: "x" } })).toMatch(/Ask its owner/);
    expect(companyError({ error: { code: "other", message: "From the API" } })).toBe("From the API");
    expect(companyError(undefined, "Fallback")).toBe("Fallback");
  });
});

describe("citations", () => {
  it("splits a claim from its source, in the company's words", () => {
    expect(citedForCompany('Eight years of Python [profile: "Python, 8 yrs"]')).toEqual({
      claim: "Eight years of Python",
      from: "From their profile: “Python, 8 yrs”",
    });
    expect(citedForCompany('Hybrid fits [job: "Hybrid"]').from).toMatch(/^From your role/);
    expect(citedForCompany("Plain")).toEqual({ claim: "Plain", from: null });
  });
});

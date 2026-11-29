import {
  Building2,
  FileText,
  Handshake,
  MessageSquare,
  Settings,
  Sparkles,
  Users,
  Briefcase,
  Receipt,
  Send,
  type LucideIcon,
} from "lucide-react";

/** `short`: the label in the phone tab bar, where space is tight. */
export type NavItem = { href: string; label: string; short?: string; icon: LucideIcon };

export const NAV_ITEMS: NavItem[] = [
  { href: "/chat", label: "Chat", icon: MessageSquare },
  { href: "/matches", label: "Matches", icon: Sparkles },
  { href: "/introductions", label: "Introductions", short: "Intros", icon: Handshake },
  { href: "/applications", label: "Applications", short: "Applied", icon: Send },
  { href: "/resume", label: "Resume", icon: FileText },
  { href: "/settings", label: "Settings", icon: Settings },
];

/** The company area, for a member of an approved organization. */
export const COMPANY_NAV_ITEMS: NavItem[] = [
  { href: "/company/chat", label: "Chat", icon: MessageSquare },
  { href: "/company/roles", label: "Roles", icon: Briefcase },
  { href: "/company/introductions", label: "Introductions", short: "Intros", icon: Handshake },
  { href: "/company/hires", label: "Hires and fees", short: "Hires", icon: Receipt },
  { href: "/company/team", label: "Team", icon: Users },
  { href: "/company/profile", label: "Company", icon: Building2 },
];

export function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** Which side of the product a page belongs to. */
export type Side = "candidate" | "company";

export function sideFor(pathname: string): Side {
  return pathname === "/company" || pathname.startsWith("/company/") ? "company" : "candidate";
}

/**
 * The navigation for this page. A company page shows company navigation only to
 * a member whose organization is approved; everyone else sees the candidate nav
 * (the company page itself then explains the access state).
 */
export function navFor(pathname: string, approved: boolean): NavItem[] {
  return sideFor(pathname) === "company" && approved ? COMPANY_NAV_ITEMS : NAV_ITEMS;
}

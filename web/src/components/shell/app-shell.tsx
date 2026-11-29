"use client";

import { Briefcase } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { AccountMenu } from "@/components/shell/account-menu";
import { Brand } from "@/components/shell/brand";
import { isActive, navFor, phoneItems, phoneMenuItems, sideFor, type Side } from "@/components/shell/nav";
import { NotificationBell } from "@/components/notifications/bell";
import type { CurrentUser } from "@/lib/api/client";
import { accessStage, type CompanyMe } from "@/lib/api/companies";
import { cn } from "@/lib/utils";

/**
 * The two sides of one account. A company member gets a clear switch between
 * "Looking for a job" and "Hiring"; anyone else gets one quiet link to ask for
 * company access, and no company navigation.
 */
export function SideSwitch({ side, compact = false }: { side: Side; compact?: boolean }) {
  const options: Array<{ side: Side; href: string; label: string; short: string }> = [
    { side: "candidate", href: "/chat", label: "Looking for a job", short: "Job search" },
    { side: "company", href: "/company", label: "Hiring", short: "Hiring" },
  ];
  return (
    <nav aria-label="Switch side" className="bg-secondary grid grid-cols-[1.6fr_1fr] gap-0.5 rounded-lg p-0.5" data-testid="side-switch">
      {options.map((o) => (
        <Link
          key={o.side}
          href={o.href}
          aria-current={side === o.side ? "page" : undefined}
          className={cn(
            "rounded-md px-2 py-1.5 text-center text-xs font-medium whitespace-nowrap transition-colors",
            side === o.side ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {compact ? o.short : o.label}
        </Link>
      ))}
    </nav>
  );
}

function HiringLink() {
  return (
    <Link
      href="/company"
      className="text-muted-foreground hover:text-foreground flex items-center gap-2 rounded-md px-2.5 py-2 text-xs"
      data-testid="hiring-link"
    >
      <Briefcase className="size-3.5" aria-hidden />
      Hiring? Ask for company access
    </Link>
  );
}

/**
 * The signed-in frame. Desktop: a sidebar. Phone: a top bar and a tab bar at
 * the bottom, so every section is one thumb away.
 */
export function AppShell({
  user,
  company = null,
  children,
}: {
  user: CurrentUser;
  company?: CompanyMe | null;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const stage = accessStage(company);
  const member = stage !== "none";
  const side = sideFor(pathname);
  const items = navFor(pathname, stage === "approved");
  const home = side === "company" && member ? "/company" : "/chat";

  return (
    <div className="bg-sidebar flex min-h-dvh">
      <a
        href="#main"
        className="bg-primary text-primary-foreground sr-only z-50 rounded-md px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col px-3 py-4 md:flex">
        <div className="flex items-center justify-between pb-6 pl-2">
          <Brand href={home} />
          <NotificationBell />
        </div>
        {member && (
          <div className="pb-4">
            <SideSwitch side={side} />
            {side === "company" && company?.organization && (
              <p className="text-muted-foreground truncate px-1 pt-2 text-xs" data-testid="org-name">
                {company.organization.name}
              </p>
            )}
          </div>
        )}
        <nav aria-label="Main" className="flex flex-1 flex-col gap-1">
          {items.map(({ href, label, icon: Icon }) => {
            const active = isActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "group flex min-h-10 items-center gap-3 rounded-xl px-3 text-[0.95rem] transition-[background-color,color] duration-200",
                  active ? "bg-card text-foreground font-medium shadow-[0_1px_2px_rgb(0_0_0/0.06),0_0_0_1px_var(--border)]" : "text-muted-foreground hover:bg-card/70 hover:text-foreground",
                )}
              >
                <Icon className="size-[1.05rem] transition-transform duration-200 group-hover:scale-110" aria-hidden />
                {label}
              </Link>
            );
          })}
          {!member && side === "candidate" && (
            <div className="mt-auto">
              <HiringLink />
            </div>
          )}
        </nav>
        <div className="bg-card flex items-center gap-2.5 rounded-2xl border p-2 shadow-[0_1px_2px_rgb(0_0_0/0.04)]">
          <AccountMenu user={user} align="start" />
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{user.name || user.email.split("@")[0]}</p>
            <p className="text-muted-foreground truncate text-xs">{user.email}</p>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="bg-background/95 sticky top-0 z-40 flex h-14 items-center justify-between gap-2 border-b px-4 backdrop-blur md:hidden">
          <Brand href={home} compact={member} />
          <div className="flex items-center gap-1">
            {member && (
              <div className="w-40">
                <SideSwitch side={side} compact />
              </div>
            )}
            <NotificationBell />
            <AccountMenu user={user} extra={phoneMenuItems(items).filter((i) => i.href !== "/settings")} />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="bg-background flex flex-1 flex-col pb-20 focus:outline-none md:my-3 md:mr-3 md:overflow-hidden md:rounded-3xl md:border md:pb-0 md:shadow-[0_1px_3px_rgb(0_0_0/0.04)]">
          {children}
          {!member && side === "candidate" && (
            <div className="px-2 pb-2 md:hidden">
              <HiringLink />
            </div>
          )}
        </main>
        <nav
          aria-label="Main"
          className="bg-background/95 fixed inset-x-0 bottom-0 z-40 grid border-t pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden"
          style={{ gridTemplateColumns: `repeat(${phoneItems(items).length}, minmax(0, 1fr))` }}
        >
          {phoneItems(items).map(({ href, label, short, icon: Icon }) => {
            const active = isActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                title={label}
                className={cn(
                  "flex min-h-14 flex-col items-center justify-center gap-1 py-2 text-xs",
                  active ? "text-foreground font-semibold" : "text-muted-foreground",
                )}
              >
                <Icon className="size-5" aria-hidden />
                {short ?? label}
              </Link>
            );
          })}
        </nav>
      </div>
    </div>
  );
}

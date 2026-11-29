"use client";

import { Bell } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import { cn } from "@/lib/utils";

const POLL_MS = 60_000;
export const UNREAD_EVENT = "notifications:changed";

/** The unread count, refreshed on navigation, every minute, and when a list marks something read. */
function useUnread(): number {
  const pathname = usePathname();
  const [unread, setUnread] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    // A plain fetch, not browserApi(): a 401 here (say, mid sign-out) must not redirect.
    const load = () =>
      void fetch("/api/delivery/notifications/unread-count", { credentials: "same-origin" })
        .then((r) => (r.ok ? (r.json() as Promise<{ unread: number }>) : null))
        .then((data) => alive && data && setUnread(data.unread))
        .catch(() => undefined);
    load();
    const timer = window.setInterval(load, POLL_MS);
    window.addEventListener(UNREAD_EVENT, load);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener(UNREAD_EVENT, load);
    };
  }, [pathname]);
  return unread;
}

export function NotificationBell({ className }: { className?: string }) {
  const unread = useUnread();
  const pathname = usePathname();
  const label = unread === 0 ? "Notifications" : `Notifications, ${unread} unread`;
  return (
    <Link
      href="/notifications"
      aria-label={label}
      aria-current={pathname === "/notifications" ? "page" : undefined}
      data-testid="bell"
      className={cn(
        "hover:bg-secondary text-muted-foreground hover:text-foreground relative grid size-9 place-items-center rounded-md",
        pathname === "/notifications" && "bg-accent text-accent-foreground",
        className,
      )}
    >
      <Bell className="size-5" aria-hidden />
      {unread > 0 && (
        <span
          aria-hidden
          data-testid="unread-count"
          className="bg-destructive absolute -top-0.5 -right-0.5 grid h-4 min-w-4 place-items-center rounded-full px-1 text-[0.625rem] leading-none font-semibold text-destructive-foreground"
        >
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </Link>
  );
}

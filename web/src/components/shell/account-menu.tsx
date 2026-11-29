"use client";

import { LogOut, Moon, Settings, Shield, Sun, SunMoon } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import type { NavItem } from "@/components/shell/nav";
import { signOut } from "@/components/shell/sign-out";
import type { CurrentUser } from "@/lib/api/client";
import { setTheme, type Theme } from "@/lib/theme";
import { useTheme } from "@/lib/use-theme";
import { cn } from "@/lib/utils";

const NEXT_THEME: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };
const THEME_LABEL: Record<Theme, string> = {
  system: "Theme: match system",
  light: "Theme: light",
  dark: "Theme: dark",
};
const THEME_ICON = { system: SunMoon, light: Sun, dark: Moon };

export function initials(user: Pick<CurrentUser, "name" | "email">): string {
  const source = user.name?.trim() || user.email;
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? "")).toUpperCase();
}

/** The account button and its menu: who is signed in, settings, theme, sign out. */
export function AccountMenu({
  user,
  align = "end",
  extra = [],
  wide = false,
}: {
  /** The sidebar's card: the button shows the name and email too, and fills its space. */
  wide?: boolean;
  user: CurrentUser;
  align?: "start" | "end";
  /** Pages that are not in the phone tab bar (the menu holds them on a phone). */
  extra?: NavItem[];
}) {
  const [open, setOpen] = React.useState(false);
  const theme = useTheme();
  const [signingOut, setSigningOut] = React.useState(false);
  const rootRef = React.useRef<HTMLDivElement>(null);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const menuId = React.useId();

  React.useEffect(() => {
    if (!open) return;
    const firstItem = rootRef.current?.querySelector<HTMLElement>('[role="menuitem"]');
    firstItem?.focus();
    const onPointer = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [open]);

  const onMenuKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(
      rootRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [],
    );
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
      buttonRef.current?.focus();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      items[(index + 1) % items.length]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      items[(index - 1 + items.length) % items.length]?.focus();
    } else if (event.key === "Tab") {
      setOpen(false);
    }
  };

  const ThemeIcon = THEME_ICON[theme];
  const itemClass =
    "flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-sm hover:bg-secondary focus-visible:bg-secondary focus-visible:outline-none [&_svg]:size-4 [&_svg]:text-muted-foreground";

  return (
    <div ref={rootRef} className={cn("relative", wide && "min-w-0 flex-1")}>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((value) => !value)}
        className={cn("hover:bg-secondary flex items-center text-left text-sm transition-colors", wide ? "w-full gap-2.5 rounded-xl p-1.5" : "gap-2 rounded-md p-1.5")}
      >
        <span className="bg-accent text-accent-foreground grid size-8 shrink-0 place-items-center rounded-full text-xs font-semibold">
          {initials(user)}
        </span>
        {wide && (
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium">{user.name || user.email.split("@")[0]}</span>
            <span className="text-muted-foreground block truncate text-xs">{user.email}</span>
          </span>
        )}
        <span className="sr-only">Account menu for {user.email}</span>
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          aria-label="Account"
          onKeyDown={onMenuKey}
          className={cn(
            "bg-popover text-popover-foreground absolute z-50 mt-2 w-64 rounded-2xl border p-1.5 shadow-lg",
            align === "end" ? "right-0" : "left-0 bottom-full mb-2 mt-0",
          )}
        >
          <div className="border-b px-2.5 pt-1.5 pb-2.5">
            <p className="truncate text-sm font-medium">{user.name || user.email.split("@")[0]}</p>
            <p className="text-muted-foreground truncate text-xs">{user.email}</p>
          </div>
          <div className="flex flex-col pt-1.5">
            {extra.map(({ href, label, icon: Icon }) => (
              <Link key={href} role="menuitem" href={href} className={itemClass} onClick={() => setOpen(false)}>
                <Icon aria-hidden />
                {label}
              </Link>
            ))}
            <Link role="menuitem" href="/settings" className={itemClass} onClick={() => setOpen(false)}>
              <Settings aria-hidden />
              Settings
            </Link>
            {user.role === "admin" && (
              <Link role="menuitem" href="/admin" className={itemClass} onClick={() => setOpen(false)} data-testid="admin-link">
                <Shield aria-hidden />
                Admin
              </Link>
            )}
            <button
              role="menuitem"
              type="button"
              className={itemClass}
              onClick={() => {
                const next = NEXT_THEME[theme];
                setTheme(next);
              }}
            >
              <ThemeIcon aria-hidden />
              {THEME_LABEL[theme]}
            </button>
            <button
              role="menuitem"
              type="button"
              className={itemClass}
              disabled={signingOut}
              onClick={() => {
                setSigningOut(true);
                void signOut();
              }}
            >
              <LogOut aria-hidden />
              {signingOut ? "Signing out…" : "Sign out"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

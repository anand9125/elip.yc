import Link from "next/link";

import { productName } from "@/lib/config";

/** Two circles meeting: the two sides of a hire. Our own mark, name-independent. */
export function Mark({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden focusable="false">
      <circle cx="12" cy="16" r="8" fill="none" stroke="currentColor" strokeWidth="3" />
      <circle cx="20" cy="16" r="8" fill="currentColor" fillOpacity="0.35" stroke="currentColor" strokeWidth="3" />
    </svg>
  );
}


/**
 * The product mark, the same everywhere (app, public pages, marketing, the
 * tab icon): two circles meeting on the accent, and the name from config.
 * `compact`: the mark only (the name stays for screen readers).
 */
export function Brand({ href = "/", compact = false }: { href?: string; compact?: boolean }) {
  return (
    <Link href={href} className="inline-flex items-center gap-2 rounded-md text-base font-semibold tracking-tight">
      <span aria-hidden className="bg-primary text-primary-foreground grid size-7 place-items-center rounded-md">
        <Mark className="size-5" />
      </span>
      <span className={compact ? "sr-only" : undefined}>{productName}</span>
    </Link>
  );
}

/** The frame of a public page outside the app (an email link, a job page). */
export function PublicShell({ children, width = "max-w-3xl" }: { children: React.ReactNode; width?: string }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex h-14 items-center border-b px-4 sm:px-8">
        <Brand />
      </header>
      <main id="main" className={`mx-auto flex w-full ${width} flex-1 flex-col gap-6 px-4 py-6 sm:py-10`}>
        {children}
      </main>
    </div>
  );
}

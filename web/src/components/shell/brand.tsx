import Link from "next/link";

import { productName } from "@/lib/config";

/**
 * Two discs that overlap, with the part they share cut out: the two sides of
 * a hire, and the place they meet. Solid shapes, so it holds at tab-icon size.
 */
export function Mark({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden focusable="false">
      <path
        fill="currentColor"
        fillRule="evenodd"
        d="M4 16a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z M12 16a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z"
      />
    </svg>
  );
}

/**
 * The product mark, the same everywhere (app, public pages, the tab icon):
 * the mark on a black tile, and the name from config in the display serif.
 * `compact`: the mark only (the name stays for screen readers).
 */
export function Brand({ href = "/", compact = false }: { href?: string; compact?: boolean }) {
  return (
    <Link href={href} className="group inline-flex items-center gap-2.5 rounded-lg">
      <span aria-hidden className="bg-primary text-primary-foreground grid size-8 place-items-center rounded-[0.6rem] transition-transform duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:-rotate-6">
        <Mark className="size-[1.35rem]" />
      </span>
      <span className={compact ? "sr-only" : "font-display text-[1.45rem] leading-none tracking-[-0.02em]"}>{productName}</span>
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

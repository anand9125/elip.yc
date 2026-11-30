import Link from "next/link";

import { productName } from "@/lib/config";

/** The name as the logo writes it: lowercase, with a full stop ("kith."). */
const wordmark = `${productName.toLowerCase()}.`;

/** The short form, for a tile where the whole word does not fit: the first letter and the full stop. */
export function Mark({ className = "" }: { className?: string }) {
  return (
    <span aria-hidden className={`font-display leading-none tracking-[-0.03em] ${className}`}>
      {wordmark[0]}.
    </span>
  );
}

/**
 * The logo, the same everywhere: the name in the display serif, lowercase,
 * with a full stop, and nothing else. `compact`: the short form on a black
 * tile (the name stays for screen readers).
 */
export function Brand({ href = "/", compact = false }: { href?: string; compact?: boolean }) {
  return (
    <Link href={href} className="inline-flex items-center rounded-lg">
      {compact ? (
        <>
          <span aria-hidden className="bg-primary text-primary-foreground grid size-9 place-items-center rounded-[0.65rem] pb-0.5">
            <Mark className="text-[1.35rem]" />
          </span>
          <span className="sr-only">{productName}</span>
        </>
      ) : (
        // The visible word is the link's name: a separate label would not contain it.
        <span className="font-display text-[1.75rem] leading-none tracking-[-0.03em]">{wordmark}</span>
      )}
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

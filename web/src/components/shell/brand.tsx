import Link from "next/link";

import { productName } from "@/lib/config";

/** The product mark: a plain wordmark from the one config value. */
/** `compact`: the mark only (the name stays for screen readers), for a crowded phone header. */
export function Brand({ href = "/", compact = false }: { href?: string; compact?: boolean }) {
  return (
    <Link
      href={href}
      className="inline-flex items-center gap-2 rounded-md text-base font-semibold tracking-tight"
    >
      <span aria-hidden className="bg-primary text-primary-foreground grid size-7 place-items-center rounded-md text-sm">
        {productName.charAt(0).toUpperCase()}
      </span>
      <span className={compact ? "sr-only" : undefined}>{productName}</span>
    </Link>
  );
}

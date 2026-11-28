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

export function Wordmark({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="text-foreground inline-flex items-center gap-2 rounded-md text-lg font-semibold tracking-tight">
      <Mark className="text-primary size-7" />
      <span>{productName}</span>
    </Link>
  );
}

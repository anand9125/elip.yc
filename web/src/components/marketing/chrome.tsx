import Link from "next/link";

import { productName } from "@/lib/config";

import { Wordmark } from "./wordmark";

const NAV = [
  { href: "/companies", label: "For companies" },
  { href: "/pricing", label: "Pricing" },
  { href: "/questions", label: "Questions" },
];

const link = "text-muted-foreground hover:text-foreground rounded-sm underline-offset-4 hover:underline";

export function SiteHeader() {
  return (
    <header className="bg-background/85 top-0 z-40 backdrop-blur sm:sticky">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
        <Wordmark />
        <nav aria-label="Main" className="order-3 w-full sm:order-2 sm:w-auto">
          <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
            {NAV.map((n) => (
              <li key={n.href}>
                <Link href={n.href} className={link}>
                  {n.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <Link href="/sign-in" className="order-2 rounded-full border border-foreground/20 px-4 py-2 text-sm font-medium transition-colors hover:bg-foreground hover:text-background sm:order-3">
          Sign in
        </Link>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="mt-24 border-t">
      <div className="text-muted-foreground mx-auto flex max-w-6xl flex-col gap-4 px-4 py-8 text-sm sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <p>
          {productName}. Free for job seekers. Companies pay only on a hire.
        </p>
        <nav aria-label="Footer">
          <ul className="flex flex-wrap gap-x-5 gap-y-1">
            {[{ href: "/", label: "Home" }, ...NAV, { href: "/terms", label: "Terms" }, { href: "/privacy", label: "Privacy" }, { href: "/llms.txt", label: "Plain text" }].map((n) => (
              <li key={n.href}>
                <Link href={n.href} className={link} prefetch={n.href.endsWith(".txt") ? false : undefined}>
                  {n.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </footer>
  );
}

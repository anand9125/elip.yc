"use client";

import { Ban } from "lucide-react";
import { useEffect, useState } from "react";

import { productName } from "@/lib/config";

import { Tilt } from "./tilt";

/**
 * The picture beside the sign-in form, in the same frame as the first-run
 * setup: a card on a stack of sheets, leaning toward the pointer, over the
 * mark drawn large. Here the card is a sample of what the product gives you:
 * a morning's roles for a job seeker, a shortlist for a company. It turns to
 * another example every few seconds. All example data.
 */
type Line = { title: string; under: string; tag: string; strong?: boolean };
type Sample = { greeting: string; count: string; lines: Line[]; aside: string };

const MORNINGS: Sample[] = [
  {
    greeting: "Good morning, Asha.",
    count: "3 roles worth a look.",
    lines: [
      { title: "Senior Backend Engineer", under: "Northwind · Remote (India)", tag: "Strong fit", strong: true },
      { title: "Payments Platform Engineer", under: "Arden · Remote (India)", tag: "Fit" },
      { title: "Engineering Manager, Ledger", under: "Harborline · Remote (India)", tag: "Stretch" },
    ],
    aside: "3 set aside by your dealbreakers",
  },
  {
    greeting: "Good morning, Ben.",
    count: "2 roles worth a look.",
    lines: [
      { title: "Product Designer", under: "Alder · Hybrid, Pune", tag: "Strong fit", strong: true },
      { title: "Design Systems Lead", under: "Opal · Remote", tag: "Stretch" },
    ],
    aside: "5 set aside by your dealbreakers",
  },
  {
    greeting: "Good morning, Chloe.",
    count: "One role worth a look.",
    lines: [{ title: "Data Engineer", under: "Foxglove · Remote (India)", tag: "Fit" }],
    aside: "4 set aside by your dealbreakers",
  },
];

const SHORTLISTS: Sample[] = [
  {
    greeting: "Senior Backend Engineer",
    count: "3 people who fit.",
    lines: [
      { title: "Backend engineer, 6 years", under: "Built a ledger from scratch · Bengaluru", tag: "Strong fit", strong: true },
      { title: "Platform engineer, 8 years", under: "Ran payments at scale · Pune", tag: "Fit" },
      { title: "Staff engineer, 10 years", under: "Led a team of four · Remote", tag: "Fit" },
    ],
    aside: "Names are shared when they say yes",
  },
  {
    greeting: "Product Designer",
    count: "2 people who fit.",
    lines: [
      { title: "Product designer, 5 years", under: "Shipped a design system · Mumbai", tag: "Strong fit", strong: true },
      { title: "UX designer, 4 years", under: "Research-led, fintech · Remote", tag: "Stretch" },
    ],
    aside: "Names are shared when they say yes",
  },
];

export function SamplePanel({ kind }: { kind: "seeker" | "company" }) {
  const samples = kind === "company" ? SHORTLISTS : MORNINGS;
  const [at, setAt] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const t = window.setInterval(() => setAt((n) => n + 1), 4600);
    return () => window.clearInterval(t);
  }, []);
  const s = samples[at % samples.length]!;

  return (
    <aside aria-hidden className="bg-secondary relative isolate hidden min-h-0 items-center justify-center overflow-hidden rounded-3xl p-8 [perspective:1400px] lg:flex xl:p-12">
      {/* The mark, drawn large: two circles sliding in to meet. */}
      <svg viewBox="0 0 800 600" className="text-foreground absolute top-1/2 left-1/2 -z-10 w-[64rem] max-w-none -translate-x-1/2 -translate-y-1/2" fill="none">
        <circle className="meet-l" cx="330" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" />
        <circle className="meet-r" cx="470" cy="300" r="250" stroke="currentColor" strokeOpacity="0.09" strokeWidth="1.5" />
      </svg>
      <Tilt className="w-full max-w-md">
        <div className="relative w-full pb-5">
          <div className="bg-card absolute inset-x-8 top-8 bottom-0 rounded-3xl border opacity-60" />
          <div className="bg-card absolute inset-x-4 top-4 bottom-2.5 rounded-3xl border" />
          <div className="note-rise bg-card relative overflow-hidden rounded-3xl border shadow-[0_30px_60px_-36px_rgb(0_0_0/0.35)]">
            <div className="flex items-start justify-between gap-4 border-b px-6 pt-6 pb-5">
              <div className="min-w-0">
                <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">{kind === "company" ? "A shortlist" : `A morning in ${productName}`}</p>
                <p key={at} className="msg-in font-display mt-1.5 text-3xl leading-tight tracking-[-0.02em]">
                  {s.greeting}
                  <span className="text-muted-foreground block">{s.count}</span>
                </p>
              </div>
              <p className="text-muted-foreground mt-1 inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-xs tabular-nums">
                <span className="stream-dot bg-foreground size-1.5 rounded-full" />
                {kind === "company" ? "Example" : "7:00"}
              </p>
            </div>

            <ul key={at} className="cascade min-h-[13.5rem]">
              {s.lines.map((l, i) => (
                <li key={l.title} className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 border-b px-6 py-4" style={{ "--n": i } as React.CSSProperties}>
                  <span className="font-display bg-secondary grid size-10 place-items-center rounded-xl border text-lg">{(kind === "company" ? l.title : l.under)[0]}</span>
                  <span className="min-w-0">
                    <span className="block truncate font-semibold">{l.title}</span>
                    <span className="text-muted-foreground block truncate text-sm">{l.under}</span>
                  </span>
                  <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${l.strong ? "bg-foreground text-background border-foreground" : "border-foreground/25"}`}>{l.tag}</span>
                </li>
              ))}
            </ul>

            <div className="bg-secondary/50 text-muted-foreground flex items-center justify-between gap-3 px-6 py-3.5 text-sm">
              <span key={at} className="msg-in flex min-w-0 items-center gap-2.5">
                <Ban className="size-4 shrink-0" />
                <span className="truncate">{s.aside}</span>
              </span>
              <span className="shrink-0 text-xs">Example data</span>
            </div>
          </div>
        </div>
      </Tilt>
    </aside>
  );
}

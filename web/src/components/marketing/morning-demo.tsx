"use client";

import { Check } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { DIGEST_TERMS } from "./terms";

/**
 * The home page's working picture: one morning's note, with dealbreakers the
 * visitor can switch. A role that crosses a rule moves to the set-aside list
 * with the rule named, which is the thing the product does that a job board
 * does not. All of it is example data.
 */
type Rule = "remote" | "crypto" | "oncall";

const RULES: { id: Rule; label: string }[] = [
  { id: "remote", label: "Remote only" },
  { id: "crypto", label: "No crypto companies" },
  { id: "oncall", label: "No weekly on-call" },
];

type Role = { id: string; title: string; company: string; place: string; fit: "Strong fit" | "Fit" | "Stretch"; why: string; breaks?: Rule; because?: string };

/** Best first. */
const ROLES: Role[] = [
  { id: "northwind", title: "Senior Backend Engineer", company: "Northwind", place: "Remote (India)", fit: "Strong fit", why: "Six years of payment APIs, and they want someone to own the ledger." },
  { id: "lumen", title: "Payments Platform Engineer", company: "Lumen Pay", place: "Hybrid, Pune", fit: "Fit", why: "Your Postgres work at scale is the core of this team.", breaks: "remote", because: "Hybrid, 3 days in Pune" },
  { id: "coinly", title: "Backend Engineer", company: "Coinly", place: "Remote", fit: "Fit", why: "A small team that ships a settlement API every week.", breaks: "crypto", because: "Crypto exchange" },
  { id: "brightside", title: "Platform Engineer", company: "Brightside", place: "Bengaluru", fit: "Fit", why: "They run the queues you have run for four years.", breaks: "remote", because: "On site, 5 days a week" },
  { id: "fernhill", title: "Staff Engineer, Ledger", company: "Fernhill", place: "Remote (India)", fit: "Stretch", why: "The scope is a step up; your ledger work is the way in.", breaks: "oncall", because: "On call every week" },
  { id: "harborline", title: "Engineering Manager, Ledger", company: "Harborline", place: "Remote (India)", fit: "Stretch", why: "You led four people; they want someone who has led ten." },
];

/** No colour: the strongest label is solid, the weakest is quiet. */
const FIT_TONE: Record<Role["fit"], string> = {
  "Strong fit": "bg-foreground text-background border-foreground",
  Fit: "border-foreground/40",
  Stretch: "text-muted-foreground border-foreground/15",
};

const ruleLabel = (id: Rule) => RULES.find((r) => r.id === id)!.label;

/** A company's initial on a tile, standing in for a logo. */
function Monogram({ name, quiet = false }: { name: string; quiet?: boolean }) {
  return (
    <span aria-hidden className={`font-display grid shrink-0 place-items-center rounded-xl border ${quiet ? "text-muted-foreground size-8 text-base" : "bg-secondary size-11 text-xl"}`}>
      {name[0]}
    </span>
  );
}

/** Where the browser can, each role glides to its new place instead of jumping. */
function glide(apply: () => void) {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!still && typeof document.startViewTransition === "function") document.startViewTransition(() => flushSync(apply));
  else apply();
}

export function MorningDemo() {
  const [on, setOn] = useState<Record<Rule, boolean>>({ remote: true, crypto: true, oncall: false });
  const touched = useRef(false);

  const aside = ROLES.filter((r) => r.breaks && on[r.breaks]);
  const sent = ROLES.filter((r) => !(r.breaks && on[r.breaks])).slice(0, DIGEST_TERMS.maxMatches);

  // Once, a moment after the page loads, it switches a rule itself so the
  // visitor sees a role move before touching anything. Not if they already did.
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setTimeout(() => {
      if (!touched.current) glide(() => setOn((s) => ({ ...s, oncall: true })));
    }, 2600);
    return () => window.clearTimeout(timer);
  }, []);

  return (
    <div className="flex flex-col gap-5" data-testid="morning-demo">
      <fieldset>
        <legend className="text-muted-foreground mb-3 text-sm">Your dealbreakers. Switch one and watch the morning change.</legend>
        <div className="flex flex-wrap gap-2">
          {RULES.map((r) => (
            <button
              key={r.id}
              type="button"
              aria-pressed={on[r.id]}
              onClick={() => {
                touched.current = true;
                glide(() => setOn((s) => ({ ...s, [r.id]: !s[r.id] })));
              }}
              className={`inline-flex min-h-11 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-[background-color,color,scale] duration-200 active:scale-[0.96] ${
                on[r.id] ? "bg-foreground text-background border-foreground" : "bg-card hover:bg-secondary border-foreground/20"
              }`}
            >
              {on[r.id] ? <Check className="size-4" aria-hidden /> : <span className="border-foreground/40 size-3.5 rounded-full border" aria-hidden />}
              {r.label}
            </button>
          ))}
        </div>
      </fieldset>

      {/* The note, on top of two more sheets: the mornings before it. */}
      <div className="relative pb-5">
        <div aria-hidden className="bg-card absolute inset-x-8 top-8 bottom-0 rounded-3xl border opacity-60" />
        <div aria-hidden className="bg-card absolute inset-x-4 top-4 bottom-2.5 rounded-3xl border" />
        <div className="bg-card text-card-foreground relative overflow-hidden rounded-3xl border shadow-[0_30px_60px_-36px_rgb(0_0_0/0.35)]" aria-live="polite">
          <div className="flex items-start justify-between gap-4 px-5 pt-6 pb-5 sm:px-7 sm:pt-7">
            <p className="font-display text-2xl leading-tight tracking-[-0.01em] sm:text-3xl">
              Good morning, Asha.
              <span className="text-muted-foreground block">{sent.length === 1 ? "One role" : `${sent.length} roles`} worth a look.</span>
            </p>
            <p className="text-muted-foreground mt-1 inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-sm tabular-nums">
              <span className="bg-foreground size-1.5 rounded-full" aria-hidden />
              {DIGEST_TERMS.hour}:00
            </p>
          </div>

          <ul className="border-t">
            {sent.map((m) => (
              <li
                key={m.id}
                className="hover:bg-secondary/60 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 border-b px-5 py-4 transition-colors duration-200 sm:px-7"
                style={{ viewTransitionName: `role-${m.id}` }}
              >
                <Monogram name={m.company} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                    <h3 className="font-semibold">{m.title}</h3>
                    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${FIT_TONE[m.fit]}`}>{m.fit}</span>
                  </div>
                  <p className="text-muted-foreground text-sm">
                    {m.company} · {m.place}
                  </p>
                  <p className="mt-1.5 text-sm leading-relaxed">{m.why}</p>
                </div>
              </li>
            ))}
          </ul>

          <div className="bg-secondary/50 px-5 py-5 sm:px-7">
            <p className="text-muted-foreground flex items-center justify-between gap-3 text-xs font-medium tracking-wide uppercase">
              {aside.length === 0 ? "Nothing set aside" : "Set aside by your dealbreakers"}
              <span className="tabular-nums">{aside.length}</span>
            </p>
            {aside.length === 0 ? (
              <p className="text-muted-foreground mt-2 text-sm">No dealbreakers are on, so every role is in play.</p>
            ) : (
              <ul className="mt-3 flex flex-col gap-3">
                {aside.map((r) => (
                  <li key={r.id} className="flex items-center gap-3 text-sm" style={{ viewTransitionName: `role-${r.id}` }}>
                    <Monogram name={r.company} quiet />
                    <span className="min-w-0">
                      <span className="text-muted-foreground decoration-foreground/40 line-through">
                        {r.title}, {r.company}
                      </span>
                      <span className="block">
                        <span className="font-medium">{ruleLabel(r.breaks!)}</span>
                        <span className="text-muted-foreground">: {r.because}</span>
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

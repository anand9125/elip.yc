"use client";

import { Briefcase, Check, ChevronDown, Send } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { browserApi } from "@/lib/api/client";
import { myProfile } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";

/**
 * The top of the job seeker's chat: what the recruiter is searching for, in
 * one line. It opens a small sheet with the search in full (role, where, pay),
 * whether companies can find the profile (which can be changed there), and
 * the way to edit the search. Beside it, the way to the Tracker.
 */
type Search = { profileId: string; role: string | null; where: string | null; pay: string | null; visible: boolean };

/** Rupees in lakhs (L) and crores (Cr); other currencies in full. */
function pay(amount: number, currency: string): string {
  if (currency === "INR" && amount >= 100_000) {
    const crore = amount >= 10_000_000;
    return `₹${Number((amount / (crore ? 10_000_000 : 100_000)).toFixed(2))} ${crore ? "Cr" : "L"}`;
  }
  return new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(amount);
}

export function SearchBar() {
  const [search, setSearch] = React.useState<Search | null>(null);
  const [open, setOpen] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const root = React.useRef<HTMLDivElement>(null);
  const button = React.useRef<HTMLButtonElement>(null);

  React.useEffect(() => {
    void (async () => {
      const { profile } = await myProfile();
      if (!profile) return;
      const prefs = await browserApi().GET("/api/people/profiles/{profile_id}/preferences", { params: { path: { profile_id: profile.id } } });
      const items = (Array.isArray(prefs.data) ? prefs.data : ((prefs.data as { items?: unknown[] } | undefined)?.items ?? [])) as Array<{ dimension: string; operator: string; value: unknown; active?: boolean }>;
      const live = items.filter((p) => p.active !== false);
      const modes = live.find((p) => p.dimension === "work_mode" && p.operator === "in" && Array.isArray(p.value))?.value as string[] | undefined;
      const salary = live.find((p) => p.dimension === "salary" && p.operator === "gte")?.value as { amount: number; currency: string } | undefined;
      const place = profile.location?.split(",").at(-1)?.trim();
      setSearch({
        profileId: profile.id,
        role: profile.current_title ?? null,
        where: [modes?.map((m) => label(m)).join(" / "), place].filter(Boolean).join(" · ") || null,
        pay: salary ? `${pay(salary.amount, salary.currency)} a year or more` : null,
        visible: profile.visibility !== "hidden",
      });
    })();
  }, []);

  React.useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => !root.current?.contains(e.target as Node) && setOpen(false);
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  async function setVisible(visible: boolean) {
    if (!search || search.visible === visible || saving) return;
    setSaving(true);
    const { data } = await browserApi().PUT("/api/people/profiles/{profile_id}/visibility", { params: { path: { profile_id: search.profileId } }, body: { visibility: visible ? "visible" : "hidden" } });
    setSaving(false);
    if (data) setSearch({ ...search, visible: data.visibility !== "hidden" });
  }

  const line = search ? [search.role, search.where].filter(Boolean).join(" · ") || "Set up your search" : null;
  const rows: [string, string | null][] = search ? [["Role", search.role], ["Where", search.where], ["Pay", search.pay]] : [];
  const options = [
    { on: true, name: "Companies can find you", note: "Your profile is shown to companies hiring here." },
    { on: false, name: "Hidden from companies", note: "You still get your own picks." },
  ];

  return (
    <div className="flex items-center justify-between gap-3 border-b px-3 py-3 sm:px-6">
      <div ref={root} className="relative min-w-0">
        <button
          ref={button}
          type="button"
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className={cn("hover:bg-secondary inline-flex min-h-10 max-w-full min-w-0 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors duration-200", open && "bg-secondary")}
          data-testid="search-summary"
        >
          <Briefcase className="size-4 shrink-0" aria-hidden />
          {/* The button keeps a name while the summary is still loading. */}
          <span className="sr-only">Your search:</span>
          <span className="truncate">{line ?? <span className="bg-secondary inline-block h-3 w-40 animate-pulse rounded-full align-middle" />}</span>
          <ChevronDown className={cn("text-muted-foreground size-4 shrink-0 transition-transform duration-200", open && "rotate-180")} aria-hidden />
        </button>
        {open && search && (
          <div role="dialog" aria-label="Your search" className="msg-in bg-popover text-popover-foreground absolute top-full left-0 z-30 mt-2 w-[min(25rem,calc(100vw-1.5rem))] rounded-3xl border p-2 shadow-[0_24px_50px_-24px_rgb(0_0_0/0.35)]" data-testid="search-sheet">
            <div className="px-3 pt-2 pb-3">
              <p className="text-muted-foreground text-sm">Your search</p>
              <dl className="mt-2 grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5">
                {rows.map(([k, v]) => (
                  <React.Fragment key={k}>
                    <dt className="text-muted-foreground">{k}</dt>
                    <dd className={v ? "font-medium" : "text-muted-foreground"}>{v ?? "Not set"}</dd>
                  </React.Fragment>
                ))}
              </dl>
            </div>
            <div className="border-t px-1 pt-3 pb-1">
              <p className="text-muted-foreground px-2 pb-1.5 text-sm">Who can find you</p>
              <div role="radiogroup" aria-label="Who can find you" className="flex flex-col gap-0.5">
                {options.map((o) => {
                  const picked = search.visible === o.on;
                  return (
                    <button
                      key={o.name}
                      type="button"
                      role="radio"
                      aria-checked={picked}
                      disabled={saving}
                      onClick={() => void setVisible(o.on)}
                      className={cn("flex items-center gap-3 rounded-2xl px-3 py-2.5 text-left transition-colors disabled:opacity-60", picked ? "bg-secondary" : "hover:bg-secondary/60")}
                    >
                      <span aria-hidden className={cn("size-2.5 shrink-0 rounded-full border", o.on ? "bg-foreground border-foreground" : "border-foreground/50")} />
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium">{o.name}</span>
                        <span className="text-muted-foreground block text-sm">{o.note}</span>
                      </span>
                      {picked && <Check className="size-4 shrink-0" aria-hidden />}
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="mt-2 border-t px-1 pt-2.5 pb-1">
              <Link href="/settings#preferences" className="hover:bg-secondary inline-flex min-h-10 items-center rounded-xl border px-4 text-sm font-medium transition-colors">
                Edit your search
              </Link>
            </div>
          </div>
        )}
      </div>
      <Link href="/tracker" className="bg-foreground text-background hover:bg-foreground/85 inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center gap-2 rounded-xl px-3 text-sm font-medium shadow-[0_8px_18px_-10px_rgb(0_0_0/0.5)] transition-[background-color,scale] duration-200 active:scale-[0.97] sm:px-4">
        <Send className="size-4" aria-hidden /> <span className="max-sm:sr-only">Tracker</span>
      </Link>
    </div>
  );
}

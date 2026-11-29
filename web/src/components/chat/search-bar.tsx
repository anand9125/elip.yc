"use client";

import { Briefcase, ChevronDown, Sparkles } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { browserApi } from "@/lib/api/client";
import { myProfile } from "@/lib/api/people";
import { label } from "@/lib/vocab";

/**
 * The top of the job seeker's chat: what the recruiter is searching for, in
 * one line (title, how they work, where), which opens the search settings;
 * and the way to Matches.
 */
export function SearchBar() {
  const [line, setLine] = React.useState<string | null>(null);
  React.useEffect(() => {
    void (async () => {
      const { profile } = await myProfile();
      if (!profile) return;
      const prefs = await browserApi().GET("/api/people/profiles/{profile_id}/preferences", { params: { path: { profile_id: profile.id } } });
      const items = (Array.isArray(prefs.data) ? prefs.data : ((prefs.data as { items?: unknown[] } | undefined)?.items ?? [])) as Array<{ dimension: string; value: unknown }>;
      const modes = items.find((p) => p.dimension === "work_mode" && Array.isArray(p.value))?.value as string[] | undefined;
      const place = profile.location?.split(",").at(-1)?.trim();
      setLine([profile.current_title, modes?.map((m) => label(m)).join(" / "), place].filter(Boolean).join(" · ") || "Set up your search");
    })();
  }, []);
  return (
    <div className="flex items-center justify-between gap-3 border-b px-3 py-3 sm:px-6">
      <Link
        href="/settings#preferences"
        className="hover:bg-secondary inline-flex min-h-10 max-w-full min-w-0 items-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors duration-200"
        data-testid="search-summary"
      >
        <Briefcase className="size-4 shrink-0" aria-hidden />
        <span className="truncate">{line ?? <span className="bg-secondary inline-block h-3 w-40 animate-pulse rounded-full align-middle" />}</span>
        <ChevronDown className="text-muted-foreground size-4 shrink-0" aria-hidden />
      </Link>
      <Link href="/matches" className="bg-foreground text-background hover:bg-foreground/85 inline-flex min-h-10 min-w-10 shrink-0 items-center justify-center gap-2 rounded-full px-3 text-sm sm:px-4 font-medium transition-colors duration-200">
        <Sparkles className="size-4" aria-hidden /> <span className="max-sm:sr-only">Your matches</span>
      </Link>
    </div>
  );
}

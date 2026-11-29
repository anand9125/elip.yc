"use client";

import { ArrowLeft, Bookmark, Check, ChevronLeft, ChevronRight, ExternalLink, Maximize2, Minimize2, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { createPortal } from "react-dom";

import { TailorButton } from "@/components/tailoring/tailor-button";
import { browserApi } from "@/lib/api/client";
import { myProfile } from "@/lib/api/people";
import type { components } from "@/lib/api/schema";
import type { MatchCard } from "@/lib/chat/model";
import { productName } from "@/lib/config";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";

/**
 * "Your picks", docked beside the conversation (ChatScreen leaves a slot for
 * it; on a phone it covers the screen). First the list; a row opens that job
 * in the same panel: what the job is, the facts, the recruiter's take, why
 * it fits and what might be missing, and the skills asked for, ticked where
 * they are on the profile. Everything shown is the job and match as stored.
 */
type MatchView = components["schemas"]["MatchView"];
type JobRecord = components["schemas"]["JobRecord"];

/** On the Tracker, at any stage: the bookmark stays filled and saving again does not move it back. */
const tracked = (f?: string | null) => f === "saved" || f === "ready" || f === "applied" || f === "interview" || f === "offer" || f === "closed";
const iconBtn = "hover:bg-card grid size-9 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-35";
const fitTone = (l?: string | null) => (l === "strong_fit" ? "bg-foreground text-background border-foreground" : "border-foreground/25");
const stripCite = (t: string) => t.replace(/\s*\[(profile|preference|job): ".*"\]\s*$/s, "");

function Tile({ name, logo, big = false }: { name?: string | null; logo?: string | null; big?: boolean }) {
  const size = big ? "size-12 text-2xl rounded-2xl" : "size-11 text-xl rounded-xl";
  // eslint-disable-next-line @next/next/no-img-element -- a company's own logo, from any host
  if (logo) return <img src={logo} alt="" className={cn(size, "bg-card shrink-0 border object-contain")} />;
  return (
    <span aria-hidden className={cn(size, "font-display bg-secondary grid shrink-0 place-items-center border")}>
      {(name ?? "?").trim()[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

function pay(job: { salary_min?: number | null; salary_max?: number | null; salary_currency?: string | null }): string | null {
  if (!job.salary_min && !job.salary_max) return null;
  const f = (n: number) => new Intl.NumberFormat(job.salary_currency === "INR" ? "en-IN" : "en-US", { style: "currency", currency: job.salary_currency || "USD", notation: "compact", maximumFractionDigits: 1 }).format(n);
  if (job.salary_min && job.salary_max && job.salary_min !== job.salary_max) return `${f(job.salary_min)} to ${f(job.salary_max)}`;
  return job.salary_min ? `${f(job.salary_min)}+` : `Up to ${f(job.salary_max!)}`;
}

function Bullets({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <section className="flex flex-col gap-4">
      <h4 className="font-display text-2xl tracking-[-0.01em]">{title}</h4>
      <ul className="flex flex-col gap-3">
        {items.map((t, i) => (
          <li key={i} className="flex gap-3 leading-relaxed">
            <span aria-hidden className="bg-foreground/40 mt-2.5 size-1.5 shrink-0 rounded-full" />
            <span>{stripCite(t)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Detail({ match, onSave }: { match: MatchView; onSave: () => void }) {
  const [job, setJob] = React.useState<JobRecord | null>(null);
  const [mine, setMine] = React.useState<Set<string>>(new Set());
  const [scrolled, setScrolled] = React.useState(false);
  React.useEffect(() => {
    let stop = false;
    void browserApi()
      .GET("/api/jobs/{job_id}", { params: { path: { job_id: match.job_id } } })
      .then((r) => !stop && r.data && setJob(r.data as JobRecord));
    void myProfile().then(({ profile }) => !stop && profile && setMine(new Set((profile.skills ?? []).map((s) => s.name.toLowerCase()))));
    return () => {
      stop = true;
    };
  }, [match.job_id]);

  const card = match.job;
  const company = job?.company.name ?? card?.company_name ?? "A company";
  const title = job?.title ?? card?.title ?? "A job";
  const place = (job?.locations ?? card?.locations ?? []).slice(0, 2).join(" · ");
  const saved = tracked(match.feedback);
  const facts = [
    ["Level", (job?.seniority ?? card?.seniority) ? label((job?.seniority ?? card?.seniority)!) : null],
    ["Pay", pay(job ?? card ?? {})],
    ["Work", (job?.work_mode ?? card?.work_mode) ? label((job?.work_mode ?? card?.work_mode)!) : null],
    ["Type", job?.employment_type ? label(job.employment_type) : null],
  ].filter((f): f is [string, string] => Boolean(f[1]));
  const skills = job?.skills ?? [];
  const about = job?.summary?.trim() || (job?.description ? `${job.description.replace(/\s+/g, " ").slice(0, 320).trim()}…` : null);

  const actions = (
    <>
      <button type="button" onClick={onSave} disabled={saved} aria-label={saved ? "Saved" : "Save this job"} className={cn("grid size-11 shrink-0 place-items-center rounded-xl border transition-colors", saved ? "bg-foreground text-background border-foreground" : "bg-card hover:bg-secondary")}>
        <Bookmark className={cn("size-4", saved && "fill-current")} aria-hidden />
      </button>
      {card?.hosted && card.public_path ? (
        <Link href={card.public_path} className="bg-foreground text-background hover:bg-foreground/85 inline-flex h-11 items-center gap-2 rounded-xl px-5 text-sm font-medium transition-colors">
          Apply
        </Link>
      ) : (job?.url ?? card?.url) ? (
        <a href={(job?.url ?? card?.url)!} target="_blank" rel="noreferrer noopener" className="bg-foreground text-background hover:bg-foreground/85 inline-flex h-11 items-center gap-2 rounded-xl px-5 text-sm font-medium transition-colors">
          Apply <ExternalLink className="size-3.5" aria-hidden />
        </a>
      ) : null}
    </>
  );

  return (
    <div className="bg-card relative mx-3 mb-3 flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border">
      {/* Once the top has scrolled away, a slim bar keeps the job and its actions in reach. */}
      <div className={cn("bg-card/95 absolute inset-x-0 top-0 z-10 flex items-center gap-3 border-b px-5 py-3 backdrop-blur transition-[opacity,translate] duration-300", scrolled ? "opacity-100" : "pointer-events-none -translate-y-2 opacity-0")} aria-hidden={!scrolled}>
        <Tile name={company} logo={job?.company.logo_url} />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold">{title}</span>
          <span className="text-muted-foreground block truncate text-sm">{[company, place].filter(Boolean).join(", ")}</span>
        </span>
        {scrolled && actions}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto" onScroll={(e) => setScrolled(e.currentTarget.scrollTop > 150)}>
        <div key={match.id} className="stagger flex flex-col gap-8 p-6 sm:p-7">
          <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-center gap-3">
              <Tile name={company} logo={job?.company.logo_url} big />
              <span className="mr-auto min-w-0">
                <span className="block truncate font-semibold">{company}</span>
                <span className="text-muted-foreground block truncate text-sm">{place || (card?.hosted ? `Hiring through ${productName}` : "")}</span>
              </span>
              {match.label && <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", fitTone(match.label))}>{label(match.label)}</span>}
              {actions}
            </div>
            <h3 className="font-display text-4xl leading-[1.02] tracking-[-0.03em] text-balance sm:text-5xl">{title}</h3>
            {about ? <p className="text-muted-foreground text-lg leading-relaxed text-pretty">{about}</p> : !job && <span className="bg-secondary h-16 animate-pulse rounded-xl" />}
          </div>

          {facts.length > 0 && (
            <dl className="grid grid-cols-2 overflow-hidden rounded-2xl border sm:grid-flow-col sm:auto-cols-fr sm:grid-cols-none">
              {facts.map(([k, v]) => (
                <div key={k} className="-mt-px -ml-px flex flex-col gap-1 border-t border-l px-4 py-3.5">
                  <dt className="text-muted-foreground text-sm">{k}</dt>
                  <dd className="font-medium">{v}</dd>
                </div>
              ))}
            </dl>
          )}

          <div className="bg-secondary flex gap-4 rounded-2xl border p-5">
            <span aria-hidden className="bg-foreground text-background grid size-10 shrink-0 place-items-center rounded-xl">
              <Sparkles className="size-4" />
            </span>
            <div>
              <p className="text-muted-foreground text-sm font-medium">{productName}&apos;s take</p>
              <p className="mt-0.5 text-lg leading-relaxed">{stripCite(match.headline_reason)}</p>
            </div>
          </div>

          <Bullets title="Why it fits" items={match.reasons ?? []} />
          <Bullets title="What might be missing" items={match.gaps ?? []} />
          <Bullets title="Check before you apply" items={match.to_check ?? []} />

          {skills.length > 0 && (
            <section className="flex flex-col gap-4 border-t pt-7">
              <div className="flex items-baseline justify-between gap-3">
                <h4 className="font-display text-2xl tracking-[-0.01em]">Skills they want</h4>
                <p className="text-muted-foreground flex items-center gap-1 text-sm">
                  <Check className="size-3.5" aria-hidden /> on your profile
                </p>
              </div>
              <ul className="flex flex-wrap gap-2">
                {skills.map((s) => {
                  const has = mine.has(s.toLowerCase());
                  return (
                    <li key={s} className={cn("inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium", has ? "bg-foreground text-background border-foreground" : "text-muted-foreground")}>
                      {has && <Check className="size-3.5" aria-hidden />}
                      {s}
                      {has && <span className="sr-only"> (on your profile)</span>}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          <div className="flex flex-wrap items-center gap-2 border-t pt-6">
            <TailorButton jobId={match.job_id} />
            <Link href={`/matches?match=${encodeURIComponent(match.id)}`} className="hover:bg-secondary inline-flex h-10 items-center rounded-full border px-4 text-sm font-medium transition-colors">
              Open in Matches
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}

export function PicksPanel({ cards, initial = null, onClose }: { cards: MatchCard[]; /** A match to open straight away, instead of the list. */ initial?: string | null; onClose: () => void }) {
  const [matches, setMatches] = React.useState<MatchView[] | null>(null);
  const [openId, setOpenId] = React.useState<string | null>(initial);
  const [wide, setWide] = React.useState(false);
  // Only ever mounted by a click, so the page is there to look in.
  const [slot] = React.useState<HTMLElement | null>(() => (typeof document === "undefined" ? null : (document.getElementById("chat-side") ?? document.body)));
  const closeRef = React.useRef<HTMLButtonElement>(null);

  React.useEffect(() => {
    closeRef.current?.focus();
  }, []);
  React.useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (openId !== null) setOpenId(null);
      else onClose();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [openId, onClose]);

  // The full matches behind the cards (reasons, gaps, the job), in the cards' order.
  const ids = cards.map((c) => c.match_id).join(",");
  React.useEffect(() => {
    let stop = false;
    void (async () => {
      const { profile } = await myProfile();
      if (!profile || stop) return;
      const got = await browserApi().GET("/api/matching/profiles/{profile_id}/matches", { params: { path: { profile_id: profile.id }, query: { status: "kept", limit: 100 } } });
      if (stop) return;
      const byId = new Map((got.data?.items ?? []).map((m) => [m.id, m]));
      setMatches(ids.split(",").map((id) => byId.get(id)).filter((m): m is MatchView => Boolean(m)));
    })();
    return () => {
      stop = true;
    };
  }, [ids]);

  async function save(m: MatchView) {
    const { data } = await browserApi().POST("/api/matching/matches/{match_id}/feedback", { params: { path: { match_id: m.id } }, body: { action: "saved" } });
    if (data) setMatches((list) => list?.map((x) => (x.id === m.id ? { ...x, feedback: "saved" } : x)) ?? null);
  }

  const found = openId && matches ? matches.findIndex((m) => m.id === openId) : -1;
  const open = found >= 0 ? found : null;
  const setOpen = (n: number | null) => setOpenId(n === null ? null : (matches?.[n]?.id ?? null));
  if (!slot) return null;
  const today = new Date().toLocaleDateString("en-US", { month: "short", day: "numeric" });
  const total = matches?.length ?? cards.length;
  const strong = cards.filter((m) => m.label === "strong_fit").length;
  const current = open !== null ? matches?.[open] : undefined;

  return createPortal(
    <div
      role="complementary"
      aria-label="Your picks"
      data-testid="picks-panel"
      className={cn(
        "panel-in bg-secondary flex flex-col overflow-hidden",
        // In ChatScreen's slot it fills the slot; expanded, or outside a chat, it covers the page.
        wide || slot === document.body ? "fixed inset-3 z-50 rounded-3xl border shadow-[0_30px_70px_-30px_rgb(0_0_0/0.45)]" : "h-full max-lg:fixed max-lg:inset-0 max-lg:z-50",
      )}
    >
      <div className="flex items-center gap-1 px-4 pt-4 pb-3">
        {current ? (
          <>
            <button type="button" onClick={() => setOpen(null)} aria-label="Back to your picks" className={iconBtn}>
              <ArrowLeft className="size-4" aria-hidden />
            </button>
            <p className="mr-auto min-w-0 truncate pl-1 text-sm">
              <button type="button" onClick={() => setOpen(null)} className="text-muted-foreground hover:text-foreground">
                Your picks
              </button>
              <span className="text-muted-foreground px-2">/</span>
              <span className="font-medium">{current.job?.company_name}</span>
            </p>
            <span className="text-muted-foreground px-1 text-sm tabular-nums">
              {open! + 1} of {total}
            </span>
            <button type="button" onClick={() => setOpen(open! - 1)} disabled={open === 0} aria-label="Previous pick" className={iconBtn}>
              <ChevronLeft className="size-4" aria-hidden />
            </button>
            <button type="button" onClick={() => setOpen(open! + 1)} disabled={open! >= total - 1} aria-label="Next pick" className={iconBtn}>
              <ChevronRight className="size-4" aria-hidden />
            </button>
          </>
        ) : (
          <h3 className="font-display mr-auto pl-2 text-3xl leading-none tracking-[-0.02em]">Your picks</h3>
        )}
        <button type="button" onClick={() => setWide((w) => !w)} aria-label={wide ? "Make the panel smaller" : "Make the panel larger"} className={cn(iconBtn, "max-lg:hidden")}>
          {wide ? <Minimize2 className="size-4" aria-hidden /> : <Maximize2 className="size-4" aria-hidden />}
        </button>
        <button ref={closeRef} type="button" onClick={onClose} aria-label="Close your picks" className={iconBtn}>
          <X className="size-4" aria-hidden />
        </button>
      </div>

      {current ? (
        <Detail match={current} onSave={() => void save(current)} />
      ) : openId && !matches ? (
        <div className="bg-card mx-3 mb-3 flex-1 animate-pulse rounded-2xl border" role="status" aria-label="Opening the job" />
      ) : (
        <>
          <p className="text-muted-foreground px-6 pb-3 text-sm">
            Today, {today} · {total} {total === 1 ? "role" : "roles"}
            {strong > 0 && ` · ${strong} strong ${strong === 1 ? "fit" : "fits"}`}
          </p>
          {cards.length === 0 && (
            <div className="bg-card mx-3 mb-3 flex flex-1 flex-col items-center justify-center gap-3 rounded-2xl border p-8 text-center">
              <p className="font-display text-3xl tracking-[-0.02em]">No picks yet.</p>
              <p className="text-muted-foreground max-w-[32ch] leading-relaxed">Ask me to find jobs for you in the conversation, and they will be listed here.</p>
            </div>
          )}
          <ul className={cn("cascade bg-card mx-3 mb-3 min-h-0 flex-1 divide-y overflow-y-auto rounded-2xl border", cards.length === 0 && "hidden")}>
            {cards.map((c, i) => {
              const m = matches?.find((x) => x.id === c.match_id);
              const at = matches?.findIndex((x) => x.id === c.match_id) ?? -1;
              return (
                <li key={c.match_id} className="flex items-center" style={{ "--n": i } as React.CSSProperties}>
                  <button type="button" disabled={at < 0} onClick={() => setOpen(at)} className="hover:bg-secondary/60 focus-visible:outline-ring grid min-w-0 flex-1 grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 py-4 pr-2 pl-4 text-left transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 disabled:cursor-wait">
                    <Tile name={c.company} />
                    <span className="min-w-0">
                      <span className="block truncate font-semibold">{c.title ?? "A job"}</span>
                      <span className="text-muted-foreground block truncate text-sm">{[...new Set([c.company, m?.job?.locations?.[0], m?.job?.work_mode ? label(m.job.work_mode) : null].filter(Boolean))].join(" · ")}</span>
                    </span>
                    {c.label && <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", fitTone(c.label))}>{label(c.label)}</span>}
                  </button>
                  <button type="button" onClick={() => m && void save(m)} disabled={!m || tracked(m.feedback)} aria-label={tracked(m?.feedback) ? `Saved: ${c.title}` : `Save ${c.title}`} className={cn(iconBtn, "mr-3 hover:bg-secondary disabled:opacity-100")}>
                    <Bookmark className={cn("size-4", tracked(m?.feedback) && "fill-current")} aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>,
    slot,
  );
}

/** The Picks tab: every kept match that has not been passed on, best first as the matcher ordered them. */
export function AllPicks() {
  const router = useRouter();
  const [cards, setCards] = React.useState<MatchCard[] | null>(null);
  React.useEffect(() => {
    let stop = false;
    void (async () => {
      const { profile } = await myProfile();
      if (stop) return;
      if (!profile) return setCards([]);
      const got = await browserApi().GET("/api/matching/profiles/{profile_id}/matches", { params: { path: { profile_id: profile.id }, query: { status: "kept", limit: 100 } } });
      if (stop) return;
      setCards(
        (got.data?.items ?? [])
          .filter((m) => m.feedback !== "dismissed" && m.feedback !== "not_for_me")
          .map((m) => ({ match_id: m.id, job_id: m.job_id, title: m.job?.title ?? null, company: m.job?.company_name ?? null, status: "kept" as const, label: m.label ?? null, headline_reason: m.headline_reason })),
      );
    })();
    return () => {
      stop = true;
    };
  }, []);
  if (!cards) return null;
  return <PicksPanel cards={cards} onClose={() => router.push("/chat")} />;
}

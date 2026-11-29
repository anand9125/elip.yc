"use client";

import {
  AlertTriangle,
  Ban,
  Bookmark,
  Check,
  ChevronDown,
  CircleHelp,
  ExternalLink,
  EyeOff,
  Loader2,
  MapPin,
  PauseCircle,
  RefreshCw,
  Search,
  ThumbsDown,
} from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { ApplyPanel } from "@/components/applications/apply";
import { TailorButton } from "@/components/tailoring/tailor-button";
import { productName } from "@/lib/config";
import { Badge } from "@/components/ui/badge";
import { RetryButton } from "@/components/shell/retry-button";
import { Button, buttonVariants } from "@/components/ui/button";
import { browserApi, errorMessage } from "@/lib/api/client";
import type { FeedbackAction, MatchView, RunStatus } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";
import { formatDate } from "@/lib/format";
import { myProfile } from "@/lib/api/people";

const POLL_MS = 1200;

type Load =
  | { kind: "loading" }
  | { kind: "no-profile" }
  | { kind: "ready"; profileId: string; run: RunStatus | null; kept: MatchView[]; ruled: MatchView[] }
  | { kind: "error"; message: string };

type LabelFilter = "all" | "strong_fit" | "fit" | "stretch";
const LABEL_FILTERS: LabelFilter[] = ["all", "strong_fit", "fit", "stretch"];

/**
 * `only`: show just these match ids (a morning email's matches, from a notification).
 * `digestDate`: that email's date, for the banner.
 * `focus`: one match to open and scroll to (a link from Chat).
 */
export function MatchesView({ only, digestDate, focus }: { only?: string[]; digestDate?: string; focus?: string } = {}) {
  const [state, setState] = React.useState<Load>({ kind: "loading" });
  const [tab, setTab] = React.useState<"kept" | "ruled">("kept");
  const [labelFilter, setLabelFilter] = React.useState<LabelFilter>("all");
  const [open, setOpen] = React.useState<Set<string>>(() => new Set(focus ? [focus] : []));
  const toggle = React.useCallback((id: string) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);
  const [starting, setStarting] = React.useState(false);

  const loadMatches = React.useCallback(async (profileId: string, run: RunStatus | null) => {
    const api = browserApi();
    const [kept, ruled] = await Promise.all([
      api.GET("/api/matching/profiles/{profile_id}/matches", {
        params: { path: { profile_id: profileId }, query: { status: "kept", limit: 100 } },
      }),
      api.GET("/api/matching/profiles/{profile_id}/matches", {
        params: { path: { profile_id: profileId }, query: { status: "ruled_out", limit: 200 } },
      }),
    ]);
    setState({ kind: "ready", profileId, run, kept: kept.data?.items ?? [], ruled: ruled.data?.items ?? [] });
  }, []);

  React.useEffect(() => {
    void (async () => {
      const api = browserApi();
      const mine = await myProfile();
      if (!mine.profile) {
        setState(mine.failed ? { kind: "error", message: errorMessage(mine.error) } : { kind: "no-profile" });
        return;
      }
      const profile = { data: mine.profile };
      const latest = await api.GET("/api/matching/profiles/{profile_id}/runs/latest", {
        params: { path: { profile_id: profile.data.id } },
      });
      await loadMatches(profile.data.id, latest.data ?? null);
    })();
  }, [loadMatches]);

  // A linked match: show its tab and bring it into view once the matches are in.
  const focusDone = React.useRef(false);
  React.useEffect(() => {
    if (!focus || focusDone.current || state.kind !== "ready") return;
    focusDone.current = true;
    void (async () => {
      if (state.ruled.some((m) => m.id === focus)) setTab("ruled");
      await new Promise((r) => requestAnimationFrame(r));
      const el = document.getElementById(`match-${focus}`);
      el?.scrollIntoView({ block: "start" });
      el?.querySelector<HTMLElement>("button, a")?.focus({ preventScroll: true });
    })();
  }, [focus, state]);

  // Poll a running run until it ends, then load its matches.
  const runningId = state.kind === "ready" && state.run?.state === "running" ? state.run.run_id : null;
  const profileId = state.kind === "ready" ? state.profileId : null;
  React.useEffect(() => {
    if (!runningId || !profileId) return;
    const timer = window.setInterval(async () => {
      const { data } = await browserApi().GET("/api/matching/runs/{run_id}", { params: { path: { run_id: runningId } } });
      if (!data) return;
      if (data.state === "running") {
        setState((s) => (s.kind === "ready" ? { ...s, run: data } : s));
      } else {
        window.clearInterval(timer);
        await loadMatches(profileId, data);
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [runningId, profileId, loadMatches]);

  async function start() {
    if (state.kind !== "ready") return;
    setStarting(true);
    const { data, error } = await browserApi().POST("/api/matching/profiles/{profile_id}/runs", {
      params: { path: { profile_id: state.profileId } },
      body: { trigger: "on_demand" },
    });
    setStarting(false);
    if (data) setState({ ...state, run: data });
    else setState({ kind: "error", message: errorMessage(error, "The run could not be started.") });
  }

  async function feedback(match: MatchView, action: FeedbackAction) {
    const { data } = await browserApi().POST("/api/matching/matches/{match_id}/feedback", {
      params: { path: { match_id: match.id } },
      body: { action },
    });
    if (!data) return;
    setState((s) =>
      s.kind === "ready"
        ? { ...s, kept: s.kept.map((m) => (m.id === match.id ? { ...m, feedback: action } : m)) }
        : s,
    );
  }

  if (state.kind === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm" role="status">
        <Loader2 className="size-4 animate-spin" /> Loading your matches…
      </p>
    );
  }
  if (state.kind === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-3 text-sm">
        <p className="text-destructive flex items-center gap-2">
          <AlertTriangle className="size-4" /> {state.message}
        </p>
        <RetryButton />
      </div>
    );
  }
  if (state.kind === "no-profile") {
    return (
      <div className="mx-auto flex max-w-lg flex-col items-center gap-3 py-10 text-center">
        <h2 className="text-lg font-semibold">Add your resume first</h2>
        <p className="text-muted-foreground text-sm">Matches are found from your profile and the rules you set.</p>
        <Link href="/resume" className={buttonVariants()}>
          Add your resume
        </Link>
      </div>
    );
  }

  const { run, kept, ruled } = state;
  const running = run?.state === "running" || starting;
  const onlySet = only && only.length > 0 ? new Set(only) : null;
  const inScope = onlySet ? kept.filter((m) => onlySet.has(m.id)) : kept;
  const shown = inScope.filter((m) => m.feedback !== "dismissed" && m.feedback !== "not_for_me");
  const hidden = inScope.length - shown.length;
  const countFor = (f: LabelFilter) => (f === "all" ? shown.length : shown.filter((m) => m.label === f).length);
  const visible = labelFilter === "all" ? shown : shown.filter((m) => m.label === labelFilter);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <RunSummary run={run} />
        <Button onClick={start} disabled={running} className="sm:self-start">
          {running ? <Loader2 className="animate-spin" /> : run ? <RefreshCw /> : <Search />}
          {run ? "Find matches again" : "Find matches"}
        </Button>
      </div>

      {!run && !running && (
        <div className="bg-card flex flex-col gap-2 rounded-2xl border p-4 text-sm" data-testid="first-search">
          <p className="font-medium">Ready for your first search.</p>
          <p className="text-muted-foreground">
            Press <span className="text-foreground font-medium">Find matches</span>. We read the open jobs against your
            profile and your rules, which takes about a minute. Set your dealbreakers first in{" "}
            <Link href="/settings#preferences" className="text-primary underline underline-offset-4">
              Settings
            </Link>{" "}
            or{" "}
            <Link href="/chat/new" className="text-primary underline underline-offset-4">
              Chat
            </Link>{" "}
            so nothing you would refuse comes back.
          </p>
        </div>
      )}
      {run?.state === "running" && <Funnel run={run} />}
      {run?.state === "failed" && (
        <div role="alert" className="border-destructive/30 bg-destructive/10 flex items-start gap-3 rounded-2xl border p-4 text-sm">
          <AlertTriangle className="text-destructive mt-0.5 size-4 shrink-0" />
          <div>
            <p className="font-medium">This run failed.</p>
            <p className="text-muted-foreground">
              Nothing was lost: your earlier matches are below. Try again in a minute. If it keeps failing, the
              matching service may be down.
            </p>
          </div>
        </div>
      )}
      {run?.state === "skipped" && (
        <p role="status" className="bg-secondary/60 rounded-2xl border p-3 text-sm">
          Nothing changed since your last run: same profile, same rules, same open jobs. These are the same matches.
        </p>
      )}

      {run && run.state !== "running" && (
        <>
          <div role="tablist" aria-label="Matches" className="bg-secondary inline-flex w-fit gap-1 rounded-lg p-1">
            <TabButton active={tab === "kept"} onClick={() => setTab("kept")}>
              Matches ({visible.length})
            </TabButton>
            <TabButton active={tab === "ruled"} onClick={() => setTab("ruled")}>
              Set aside ({ruled.length})
            </TabButton>
          </div>
          {tab === "kept" && onlySet && (
            <div role="status" className="bg-accent/40 flex flex-wrap items-center justify-between gap-2 rounded-2xl border p-3 text-sm" data-testid="digest-filter">
              <span>
                The matches from your morning email{digestDate ? ` of ${formatDate(digestDate)}` : ""}.
              </span>
              <Link href="/matches" className="text-primary font-medium underline underline-offset-4">
                Show all matches
              </Link>
            </div>
          )}
          {tab === "kept" && shown.length > 0 && (
            <div role="group" aria-label="Filter by label" className="flex flex-wrap gap-2" data-testid="label-filter">
              {LABEL_FILTERS.map((f) => (
                <button
                  key={f}
                  type="button"
                  aria-pressed={labelFilter === f}
                  onClick={() => setLabelFilter(f)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
                    labelFilter === f ? "bg-primary text-primary-foreground border-primary" : "bg-card hover:bg-secondary",
                  )}
                >
                  {f === "all" ? "All" : label(f)} <span className="tabular-nums opacity-80">{countFor(f)}</span>
                </button>
              ))}
            </div>
          )}
          {tab === "kept" ? (
            shown.length === 0 ? (
              <NoMatches run={run} hidden={hidden} />
            ) : visible.length === 0 ? (
              <p className="text-muted-foreground py-6 text-center text-sm">
                No “{label(labelFilter)}” matches here.{" "}
                <button type="button" className="text-primary underline underline-offset-4" onClick={() => setLabelFilter("all")}>
                  Show all
                </button>
              </p>
            ) : (
              <>
                <div className="flex justify-end">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setOpen(visible.every((m) => open.has(m.id)) ? new Set() : new Set(visible.map((m) => m.id)))}
                  >
                    {visible.every((m) => open.has(m.id)) ? "Collapse all" : "Expand all"}
                  </Button>
                </div>
                <ol className="flex flex-col gap-3" aria-label="Matches">
                  {visible.map((m) => (
                    <MatchCard
                      key={m.id}
                      match={m}
                      open={open.has(m.id)}
                      onToggle={() => toggle(m.id)}
                      onFeedback={(a) => void feedback(m, a)}
                    />
                  ))}
                </ol>
                {hidden > 0 && (
                  <p className="text-muted-foreground text-sm">
                    {hidden} you dismissed or marked “not for me” {hidden === 1 ? "is" : "are"} hidden.
                  </p>
                )}
              </>
            )
          ) : (
            <SetAside ruled={ruled} />
          )}
        </>
      )}

      {!run && (
        <div className="text-muted-foreground mx-auto flex max-w-lg flex-col gap-2 py-8 text-center text-sm">
          <p>Press “Find matches” to search the open jobs for you.</p>
          <p>
            We filter by your dealbreakers, find the closest jobs, and read each one against your profile. It takes
            about a minute.
          </p>
        </div>
      )}
    </div>
  );
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn("rounded-md px-3 py-1.5 text-sm", active ? "bg-card font-medium shadow-sm" : "text-muted-foreground")}
    >
      {children}
    </button>
  );
}

function RunSummary({ run }: { run: RunStatus | null }) {
  if (!run) return <p className="text-muted-foreground text-sm">No search yet.</p>;
  const when = new Date(run.finished_at ?? run.started_at);
  const seconds = run.duration_ms != null ? Math.max(1, Math.round(run.duration_ms / 1000)) : null;
  return (
    <p className="text-muted-foreground text-sm" data-testid="run-summary">
      {run.state === "running"
        ? "Searching now…"
        : `Last searched ${formatDate(when.toISOString(), true)}${seconds ? `, in ${seconds} s` : ""}. ${run.counts.kept} kept, ${run.counts.ruled_out} set aside.`}
      {run.state !== "running" && runDetails(run).length > 0 && (
        <span className="block text-xs" data-testid="run-details">
          {runDetails(run).join(" ")}
        </span>
      )}
    </p>
  );
}

/** "Berlin · London — Hybrid"; a location that only repeats the work mode ("Remote — Remote") shows once. */
export function placeLine(locations: string[], mode: string | null): string {
  const where = locations.slice(0, 2).join(" · ");
  if (mode && where.trim().toLowerCase() === mode.toLowerCase()) return mode;
  return [where, mode].filter(Boolean).join(" — ");
}

/** The counts that explain a run in plain words; only the ones that are not zero. */
export function runDetails(run: RunStatus): string[] {
  const c = run.counts;
  const n = (x: number, one: string, many: string) => `${x.toLocaleString()} ${x === 1 ? one : many}`;
  const out: string[] = [];
  if (c.removed_by_location > 0) out.push(`${n(c.removed_by_location, "job was", "jobs were")} in places you cannot work from.`);
  if (c.collapsed_duplicates > 0) out.push(`${n(c.collapsed_duplicates, "duplicate posting was", "duplicate postings were")} counted once.`);
  if (c.held_back > 0) out.push(`${n(c.held_back, "good match was", "good matches were")} held back so one company does not fill your list.`);
  return out;
}

const HELD_BACK = /^held back:\s*/i;

const STAGES: Array<{ key: string; label: string; count: (r: RunStatus) => string }> = [
  { key: "queued", label: "Starting", count: () => "" },
  { key: "filtered", label: "Open jobs that pass your dealbreakers", count: (r) => r.counts.eligible.toLocaleString() },
  { key: "retrieved", label: "Closest to your profile", count: (r) => String(r.counts.retrieved) },
  { key: "reranked", label: "Shortlisted", count: (r) => String(r.counts.reranked) },
  { key: "judging", label: "Read one by one", count: (r) => `${r.counts.judged} of ${r.counts.reranked}` },
];

function Funnel({ run }: { run: RunStatus }) {
  const current = Math.max(0, STAGES.findIndex((s) => s.key === run.stage));
  return (
    <ol className="bg-card flex flex-col gap-2 rounded-2xl border p-4 text-sm" aria-label="Progress" data-testid="funnel">
      {STAGES.map((stage, i) => {
        const state = i < current ? "done" : i === current ? "active" : "waiting";
        return (
          <li key={stage.key} className={cn("flex items-center gap-3", state === "waiting" && "text-muted-foreground")}>
            <span className="grid size-5 place-items-center">
              {state === "done" ? (
                <Check className="text-success size-4" />
              ) : state === "active" ? (
                <Loader2 className="text-primary size-4 animate-spin" />
              ) : (
                <span className="bg-border size-2 rounded-full" />
              )}
            </span>
            <span className="flex-1">{stage.label}</span>
            {state !== "waiting" && <span className="tabular-nums">{stage.count(run)}</span>}
          </li>
        );
      })}
      {run.counts.removed_by_dealbreaker > 0 && (
        <li className="text-muted-foreground pl-8 text-xs">
          {run.counts.removed_by_dealbreaker.toLocaleString()} open jobs removed by your dealbreakers.
        </li>
      )}
    </ol>
  );
}

function NoMatches({ run, hidden }: { run: RunStatus; hidden: number }) {
  return (
    <div className="mx-auto flex max-w-lg flex-col gap-2 py-8 text-center text-sm" data-testid="no-matches">
      <h2 className="text-base font-semibold">No matches this time</h2>
      <p className="text-muted-foreground">
        {hidden > 0
          ? "You have hidden every match from this run."
          : `We read ${run.counts.judged + run.counts.judge_cache_hits} jobs closely and none was a fit we would put forward.`}{" "}
        See “Set aside” for why, or loosen a dealbreaker in Settings.
      </p>
    </div>
  );
}

const LABEL_STYLE: Record<string, string> = {
  strong_fit: "bg-foreground text-background border-foreground",
  fit: "border-primary/30 bg-primary/10 text-primary",
  stretch: "text-muted-foreground",
};

/** 'Claim [profile: "quote"]' -> { claim, source, quote }. */
function parseCited(text: string): { claim: string; source?: string; quote?: string } {
  const m = text.match(/^(.*?)\s*\[(profile|preference|job): "(.*)"\]\s*$/s);
  return m ? { claim: m[1]!, source: m[2], quote: m[3] } : { claim: text };
}

function Cited({ text }: { text: string }) {
  const c = parseCited(text);
  return (
    <li>
      {c.claim}
      {c.quote && (
        <span className="text-muted-foreground mt-0.5 block text-xs">
          From your {c.source === "job" ? "job posting" : c.source}: “{c.quote}”
        </span>
      )}
    </li>
  );
}

function MatchCard({
  match,
  open,
  onToggle,
  onFeedback,
}: {
  match: MatchView;
  open: boolean;
  onToggle: () => void;
  onFeedback: (a: FeedbackAction) => void;
}) {
  const job = match.job;
  const reasons = match.reasons ?? [];
  const gaps = match.gaps ?? [];
  const toCheck = match.to_check ?? [];
  const place = job ? placeLine(job.locations, job.work_mode ? label(job.work_mode) : null) : "";
  const detailsId = `match-${match.id}-details`;
  const headline = parseCited(match.headline_reason).claim;
  return (
    <li id={`match-${match.id}`} className="bg-card flex scroll-mt-20 flex-col rounded-xl border" data-testid="match-card" data-open={open ? "true" : "false"}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={detailsId}
        onClick={onToggle}
        className="hover:bg-secondary/40 flex w-full items-start gap-3 rounded-xl p-4 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring sm:p-5"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-muted-foreground text-sm">{job?.company_name}</span>
            {match.label && (
              <Badge className={LABEL_STYLE[match.label]} variant="outline">
                {label(match.label)}
              </Badge>
            )}
            {match.feedback === "saved" && (
              <Badge variant="secondary">
                <Bookmark /> Saved
              </Badge>
            )}
          </span>
          <span className="text-base font-semibold">{job?.title ?? "A job"}</span>
          {job?.hosted && (
            <Badge variant="success" className="w-fit" data-testid="hosted-badge">
              Hiring through {productName}
            </Badge>
          )}
          {place && (
            <span className="text-muted-foreground flex items-center gap-1 text-sm">
              <MapPin className="size-3.5 shrink-0" aria-hidden /> {place}
            </span>
          )}
          <span className="mt-1 text-sm">{headline}</span>
        </span>
        <ChevronDown
          aria-hidden
          className={cn("text-muted-foreground mt-1 size-5 shrink-0 transition-transform", open && "rotate-180")}
        />
        <span className="sr-only">{open ? "Hide details" : "Show details"}</span>
      </button>
      {!open && job && (
        <div className="-mt-1 flex justify-end px-4 pb-3 sm:px-5">
          <TailorButton jobId={match.job_id} variant="ghost" />
        </div>
      )}
      <div id={detailsId} hidden={!open} className="flex flex-col gap-4 border-t px-4 pt-4 pb-4 sm:px-5">
        <div className="grid gap-4 text-sm md:grid-cols-3">
          {reasons.length > 0 && (
            <div>
              <h4 className="mb-1 font-medium">Why it fits</h4>
              <ul className="flex list-disc flex-col gap-1.5 pl-5">{reasons.map((r, i) => <Cited key={i} text={r} />)}</ul>
            </div>
          )}
          {gaps.length > 0 && (
            <div>
              <h4 className="mb-1 font-medium">What might be missing</h4>
              <ul className="flex list-disc flex-col gap-1.5 pl-5">{gaps.map((g, i) => <Cited key={i} text={g} />)}</ul>
            </div>
          )}
          {toCheck.length > 0 && (
            <div>
              <h4 className="mb-1 flex items-center gap-1 font-medium">
                <CircleHelp className="size-3.5" /> Check before you apply
              </h4>
              <ul className="flex list-disc flex-col gap-1.5 pl-5">{toCheck.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}
        </div>
        {job?.hosted && !job.closed && open && <ApplyPanel jobId={match.job_id} />}
        <div className="flex flex-wrap items-center gap-2 border-t pt-3">
          {job?.hosted && job.public_path && (
            <Link href={job.public_path} className={buttonVariants({ size: "sm", variant: "outline" })}>
              <ExternalLink /> Job page
            </Link>
          )}
          {job?.url && !job.hosted && (
            <a href={job.url} target="_blank" rel="noreferrer" className={buttonVariants({ size: "sm" })}>
              <ExternalLink /> View posting
            </a>
          )}
          <TailorButton jobId={match.job_id} />
          <Button size="sm" variant="outline" onClick={() => onFeedback("saved")} disabled={match.feedback === "saved"}>
            <Bookmark /> {match.feedback === "saved" ? "Saved" : "Save"}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onFeedback("dismissed")}>
            <EyeOff /> Dismiss
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onFeedback("not_for_me")}>
            <ThumbsDown /> Not for me
          </Button>
        </div>
      </div>
    </li>
  );
}

function SetAside({ ruled }: { ruled: MatchView[] }) {
  if (ruled.length === 0) {
    return <p className="text-muted-foreground py-6 text-center text-sm">Nothing was set aside in this run.</p>;
  }
  const heldBack = ruled.filter((m) => m.held_back);
  const groups = new Map<string, { title: string; byRule: boolean; items: MatchView[] }>();
  for (const m of ruled.filter((x) => !x.held_back)) {
    const key = m.rule ? `rule:${m.rule.id}` : "judge";
    const title = m.rule ? `Your dealbreaker: “${m.rule.statement}”` : "Not a fit on a close read of the posting";
    const group = groups.get(key) ?? { title, byRule: Boolean(m.rule), items: [] };
    group.items.push(m);
    groups.set(key, group);
  }
  const ordered = [...groups.values()].sort((a, b) => Number(b.byRule) - Number(a.byRule) || b.items.length - a.items.length);
  return (
    <div className="flex flex-col gap-6" data-testid="set-aside">
      <p className="text-muted-foreground text-sm">
        These open jobs came close but were ruled out. Each one shows the rule that ruled it out. A dealbreaker
        sample, not every job it removed. Good matches held back for variety are listed last.
      </p>
      {ordered.map((group) => (
        <section key={group.title} className="flex flex-col gap-2">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Ban className="text-destructive size-4" /> {group.title}{" "}
            <span className="text-muted-foreground font-normal">({group.items.length})</span>
          </h3>
          <ul className="flex flex-col divide-y rounded-2xl border">
            {group.items.map((m) => (
              <li key={m.id} id={`match-${m.id}`} className="bg-card flex scroll-mt-20 flex-col gap-1 p-3 text-sm sm:flex-row sm:items-baseline sm:gap-4" data-testid="set-aside-item">
                <div className="min-w-0 flex-1">
                  <span className="font-medium">{m.job?.title}</span>{" "}
                  <span className="text-muted-foreground">at {m.job?.company_name}</span>
                </div>
                <div className="text-muted-foreground sm:max-w-[50%] sm:text-right">{m.ruled_out_reason}</div>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {heldBack.length > 0 && (
        <section className="flex flex-col gap-2" data-testid="held-back">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <PauseCircle className="text-muted-foreground size-4" /> Held back: good matches from a company already in your list{" "}
            <span className="text-muted-foreground font-normal">({heldBack.length})</span>
          </h3>
          <p className="text-muted-foreground text-sm">
            These were not ruled out. You already have better jobs from the same company, so we kept the list varied.
            They come back if those jobs close or you dismiss them.
          </p>
          <ul className="flex flex-col divide-y rounded-2xl border">
            {heldBack.map((m) => (
              <li key={m.id} id={`match-${m.id}`} className="bg-card flex scroll-mt-20 flex-col gap-1 p-3 text-sm sm:flex-row sm:items-baseline sm:gap-4" data-testid="held-back-item">
                <div className="min-w-0 flex-1">
                  <span className="font-medium">{m.job?.title}</span>{" "}
                  <span className="text-muted-foreground">at {m.job?.company_name}</span>
                </div>
                <div className="text-muted-foreground sm:max-w-[50%] sm:text-right">{(m.ruled_out_reason ?? "").replace(HELD_BACK, "")}</div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

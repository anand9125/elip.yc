"use client";

import { ArrowUpRight, Bookmark, ChevronLeft, ChevronRight, GripVertical, Loader2, Plus, Search, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { flushSync } from "react-dom";

import { PicksPanel } from "@/components/chat/picks-panel";
import { browserApi, errorMessage } from "@/lib/api/client";
import { myProfile } from "@/lib/api/people";
import { cn } from "@/lib/utils";
import { label } from "@/lib/vocab";

/**
 * The Tracker: every job the person saved, and any they added by hand, on a
 * board of where each has got to. A card is dragged from one column to
 * another (or moved with its menu, for keyboard and touch). The move is saved
 * on the server (the newest feedback on a match; the stage of a hand-added
 * job), so the board is the same on every device.
 */
type Stage = "saved" | "ready" | "applied" | "interview" | "offer" | "closed";
type Card = {
  key: string;
  /** A match we found, or a job the person added themselves. */
  kind: "match" | "own";
  id: string;
  jobId?: string;
  company: string;
  title: string;
  stage: Stage;
  /** When it reached this column. */
  at: string | null;
  fit?: string | null;
  reason?: string;
  url?: string | null;
};

const STAGES: { id: Stage; name: string; empty: string }[] = [
  { id: "saved", name: "Saved", empty: "Jobs you save show up here." },
  { id: "ready", name: "Ready to apply", empty: "Jobs you are ready to apply to wait here." },
  { id: "applied", name: "Applied", empty: "Jobs you applied to wait here." },
  { id: "interview", name: "Interview", empty: "Drag a card here when you get an interview." },
  { id: "offer", name: "Offer", empty: "Drag a card here when an offer comes in." },
  { id: "closed", name: "Closed", empty: "Closed applications go here." },
];
const isStage = (f: unknown): f is Stage => STAGES.some((s) => s.id === f);

/** "today", "yesterday", or the date. */
function when(at: string | null): string {
  if (!at) return "";
  const d = new Date(at);
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** The line at the foot of a card: what this column means for it. */
function status(c: Card): string {
  const t = when(c.at);
  if (c.stage === "saved" || c.stage === "ready") return cap(t) || (c.stage === "saved" ? "Saved" : "Ready");
  if (c.stage === "applied") return t ? `Waiting · ${t}` : "Waiting";
  return STAGES.find((s) => s.id === c.stage)!.name;
}

/** Where the browser can, a moved card glides to its new column. */
function glide(apply: () => void) {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!still && typeof document.startViewTransition === "function") document.startViewTransition(() => flushSync(apply));
  else apply();
}

function Tile({ name }: { name?: string | null }) {
  return (
    <span aria-hidden className="font-display bg-secondary grid size-9 shrink-0 place-items-center rounded-lg border text-base">
      {(name ?? "?").trim()[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

function MoveMenu({ card, onMove, onRemove, quiet = false }: { card: Card; onMove: (to: Stage) => void; onRemove?: () => void; quiet?: boolean }) {
  return (
    <select
      aria-label={`Move ${card.title} to`}
      value={card.stage}
      onChange={(e) => (e.target.value === "remove" ? onRemove?.() : onMove(e.target.value as Stage))}
      onClick={(e) => e.stopPropagation()}
      className={cn(
        "text-muted-foreground hover:text-foreground focus-visible:outline-ring bg-card h-8 w-[7.5rem] cursor-pointer rounded-lg border px-2 text-xs font-medium transition-[color,opacity] focus-visible:outline-2",
        // On the board it stays out of the way until the card is hovered or focused; touch screens always show it.
        quiet && "max-md:w-24 md:opacity-0 md:group-focus-within:opacity-100 md:group-hover:opacity-100",
      )}
    >
      {STAGES.map((s) => (
        <option key={s.id} value={s.id}>
          {s.name}
        </option>
      ))}
      {onRemove && <option value="remove">Remove</option>}
    </select>
  );
}

const field = "border-input bg-card focus-visible:outline-ring h-12 w-full rounded-xl border px-3.5 text-base transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 aria-invalid:border-foreground aria-invalid:border-2";

/** The form beside the board for a job the person found themselves. */
function AddForm({ onAdd, onClose }: { onAdd: (c: Card) => void; onClose: () => void }) {
  const [company, setCompany] = React.useState("");
  const [role, setRole] = React.useState("");
  const [link, setLink] = React.useState("");
  const [tried, setTried] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const first = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => first.current?.focus(), []);

  const url = link.trim() ? (/^https?:\/\//i.test(link.trim()) ? link.trim() : `https://${link.trim()}`) : null;
  const badLink = url !== null && !/^https?:\/\/[^\s.]+\.[^\s]+$/i.test(url);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!company.trim() || !role.trim() || badLink) return;
    setBusy(true);
    setError(null);
    const { data, error: failed } = await browserApi().POST("/api/matching/tracked", { body: { company: company.trim(), role: role.trim(), url, stage: "applied" } });
    setBusy(false);
    if (!data) return setError(errorMessage(failed, "That could not be added. Try again."));
    onAdd({ key: `own-${data.id}`, kind: "own", id: data.id, company: data.company, title: data.role, stage: data.stage, at: data.stage_at, url: data.url });
  }

  return (
    <form onSubmit={submit} noValidate className="panel-in bg-card flex w-full shrink-0 flex-col gap-5 rounded-2xl border p-6 shadow-[0_24px_50px_-30px_rgb(0_0_0/0.4)] max-md:fixed max-md:inset-2 max-md:z-50 md:w-[24rem]" aria-label="Add an application">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-display text-3xl tracking-[-0.02em]">Add an application</h2>
        <button type="button" onClick={onClose} aria-label="Close" className="hover:bg-secondary grid size-9 place-items-center rounded-full transition-colors">
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <p className="text-muted-foreground -mt-2 text-sm leading-relaxed">A job you applied to somewhere else. It goes in Applied, and you can move it from there.</p>
      <label className="flex flex-col gap-2 text-sm font-medium">
        Company
        <input ref={first} className={field} value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Pixelcraft" autoComplete="organization" aria-invalid={tried && !company.trim() ? true : undefined} />
        {tried && !company.trim() && <span className="font-normal">Add the company.</span>}
      </label>
      <label className="flex flex-col gap-2 text-sm font-medium">
        Role
        <input className={field} value={role} onChange={(e) => setRole(e.target.value)} placeholder="Interaction Designer" aria-invalid={tried && !role.trim() ? true : undefined} />
        {tried && !role.trim() && <span className="font-normal">Add the role.</span>}
      </label>
      <label className="flex flex-col gap-2 text-sm font-medium">
        <span>
          Link to the listing <span className="text-muted-foreground font-normal">Optional</span>
        </span>
        <input className={field} type="url" inputMode="url" value={link} onChange={(e) => setLink(e.target.value)} placeholder="Paste a link" aria-invalid={tried && badLink ? true : undefined} />
        {tried && badLink && <span className="font-normal">That does not look like a link.</span>}
      </label>
      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}
      <div className="mt-auto grid grid-cols-2 gap-2">
        <button type="button" onClick={onClose} className="hover:bg-secondary h-12 rounded-full border text-sm font-medium transition-colors">
          Cancel
        </button>
        <button type="submit" disabled={busy} className="bg-foreground text-background hover:bg-foreground/85 inline-flex h-12 items-center justify-center gap-2 rounded-full text-sm font-medium transition-[background-color,scale] active:scale-[0.98] disabled:opacity-60">
          {busy && <Loader2 className="size-4 animate-spin" aria-hidden />} Add
        </button>
      </div>
    </form>
  );
}

export function Tracker() {
  const [items, setItems] = React.useState<Card[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [view, setView] = React.useState<"board" | "list">("board");
  const [query, setQuery] = React.useState("");
  const [dragging, setDragging] = React.useState<string | null>(null);
  const [over, setOver] = React.useState<Stage | null>(null);
  const [closedOpen, setClosedOpen] = React.useState(false);
  const [adding, setAdding] = React.useState(false);
  const [open, setOpen] = React.useState<{ id: string; n: number } | null>(null);

  React.useEffect(() => {
    void (async () => {
      const api = browserApi();
      const [{ profile, failed }, own] = await Promise.all([myProfile(), api.GET("/api/matching/tracked")]);
      const cards: Card[] = (own.data ?? []).map((t) => ({ key: `own-${t.id}`, kind: "own", id: t.id, company: t.company, title: t.role, stage: t.stage, at: t.stage_at, url: t.url }));
      if (failed || own.error) setError("Your tracker could not be fully loaded. Reload to try again.");
      if (profile) {
        const got = await api.GET("/api/matching/profiles/{profile_id}/matches", { params: { path: { profile_id: profile.id }, query: { status: "kept", limit: 200 } } });
        if (!got.data) setError(errorMessage(got.error, "Your tracker could not be fully loaded. Reload to try again."));
        for (const m of got.data?.items ?? []) {
          if (!isStage(m.feedback)) continue;
          cards.push({ key: `match-${m.id}`, kind: "match", id: m.id, jobId: m.job_id, company: m.job?.company_name ?? "A company", title: m.job?.title ?? "A job", stage: m.feedback, at: m.feedback_at ?? null, fit: m.label, reason: m.headline_reason, url: m.job?.url });
        }
      }
      // Newest move first within a column.
      cards.sort((a, b) => (b.at ?? "").localeCompare(a.at ?? ""));
      setItems(cards);
    })();
  }, []);

  const patch = (key: string, to: Partial<Card>) => setItems((list) => list?.map((c) => (c.key === key ? { ...c, ...to } : c)) ?? null);

  async function move(key: string, to: Stage) {
    const card = items?.find((c) => c.key === key);
    if (!card || card.stage === to) return;
    const before = { stage: card.stage, at: card.at };
    setError(null);
    if (to === "closed") setClosedOpen(true);
    glide(() => patch(key, { stage: to, at: new Date().toISOString() }));
    const api = browserApi();
    const { error: failed } =
      card.kind === "match"
        ? await api.POST("/api/matching/matches/{match_id}/feedback", { params: { path: { match_id: card.id } }, body: { action: to } })
        : await api.PATCH("/api/matching/tracked/{tracked_id}", { params: { path: { tracked_id: card.id } }, body: { stage: to } });
    if (failed) {
      // Put it back where it was, and say so.
      patch(key, before);
      setError(errorMessage(failed, "That move could not be saved. Try again."));
    }
  }

  async function remove(card: Card) {
    const { error: failed } = await browserApi().DELETE("/api/matching/tracked/{tracked_id}", { params: { path: { tracked_id: card.id } } });
    if (failed) return setError(errorMessage(failed, "That could not be removed. Try again."));
    glide(() => setItems((list) => list?.filter((c) => c.key !== card.key) ?? null));
  }

  /** A match opens beside the board; a hand-added job opens its listing, when it has one. */
  function view_(c: Card) {
    if (c.kind === "match") setOpen((o) => ({ id: c.id, n: (o?.n ?? 0) + 1 }));
    else if (c.url) window.open(c.url, "_blank", "noopener,noreferrer");
  }

  const q = query.trim().toLowerCase();
  const shown = (items ?? []).filter((c) => !q || `${c.company} ${c.title}`.toLowerCase().includes(q));
  const by = (s: Stage) => shown.filter((c) => c.stage === s);
  const moving = by("applied").length + by("interview").length + by("offer").length;
  const panelCards = shown.filter((c) => c.kind === "match").map((c) => ({ match_id: c.id, job_id: c.jobId!, title: c.title, company: c.company, status: "kept" as const, label: c.fit ?? null, headline_reason: c.reason ?? "" }));
  const addButton = (
    <button type="button" onClick={() => setAdding(true)} className="text-muted-foreground hover:text-foreground hover:border-foreground/40 flex min-h-11 w-full items-center justify-center gap-2 rounded-xl border border-dashed text-sm font-medium transition-colors">
      <Plus className="size-4" aria-hidden /> Add application
    </button>
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col md:h-[calc(100dvh-1.5rem)]">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 px-4 pt-6 pb-4 sm:px-8 sm:pt-8">
        <h1 className="note-rise font-display mr-auto text-4xl leading-none tracking-[-0.03em] sm:text-5xl">Tracker</h1>
        <label className="bg-card focus-within:border-foreground/40 flex h-11 w-full items-center gap-2 rounded-full border px-4 transition-colors sm:w-72">
          <Search className="text-muted-foreground size-4 shrink-0" aria-hidden />
          <span className="sr-only">Search companies</span>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search companies" className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-sm outline-none" />
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-3 px-4 pb-4 sm:px-8">
        <div role="group" aria-label="View" className="bg-secondary inline-flex gap-1 rounded-full border p-1">
          {(["board", "list"] as const).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)} className={cn("min-h-9 rounded-full px-4 text-sm font-medium capitalize transition-colors duration-200", view === v ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground")}>
              {v}
            </button>
          ))}
        </div>
        <p className="bg-card inline-flex min-h-9 items-center gap-2 rounded-full border px-4 text-sm font-medium tabular-nums">
          <span className={cn("size-1.5 rounded-full", moving > 0 ? "stream-dot bg-foreground" : "bg-foreground/25")} aria-hidden />
          In progress · {items === null ? "…" : moving}
        </p>
        <Link href="/applications" className="text-muted-foreground hover:text-foreground ml-auto text-sm underline-offset-4 hover:underline">
          Applications sent here
        </Link>
      </div>

      {error && (
        <p role="alert" className="text-destructive px-4 pb-3 text-sm sm:px-8">
          {error}
        </p>
      )}

      {items === null ? (
        <p role="status" className="text-muted-foreground flex items-center gap-2 px-4 text-sm sm:px-8">
          <Loader2 className="size-4 animate-spin" aria-hidden /> Loading your tracker…
        </p>
      ) : view === "board" ? (
        <div className="bg-secondary/50 mx-2 mb-2 flex min-h-0 flex-1 gap-2 overflow-x-auto rounded-3xl border p-2 sm:mx-4 sm:mb-4" data-testid="tracker-board">
          {STAGES.map((s) => {
            const list = by(s.id);
            const target = dragging !== null && over === s.id;
            // With the form open the last two columns make room for it.
            if (adding && (s.id === "offer" || s.id === "closed")) return null;
            if (s.id === "closed" && !closedOpen && !target)
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setClosedOpen(true)}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setOver("closed");
                  }}
                  aria-label={`Show Closed (${list.length})`}
                  className="bg-background hover:bg-card flex w-14 shrink-0 flex-col items-center gap-4 rounded-2xl border py-4 transition-colors"
                >
                  <ChevronLeft className="size-4" aria-hidden />
                  <span className="font-medium [writing-mode:vertical-rl]">Closed</span>
                  <span className="text-muted-foreground text-xs tabular-nums">{list.length}</span>
                </button>
              );
            return (
              <section
                key={s.id}
                aria-label={s.name}
                data-stage={s.id}
                onDragOver={(e) => {
                  if (dragging === null) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = "move";
                  if (over !== s.id) setOver(s.id);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const key = e.dataTransfer.getData("text/plain") || dragging;
                  setDragging(null);
                  setOver(null);
                  if (key) void move(key, s.id);
                }}
                className={cn("flex flex-1 basis-0 flex-col rounded-2xl border", adding ? "min-w-40" : "min-w-52", "transition-[background-color,border-color,box-shadow] duration-200", target ? "border-foreground bg-card shadow-[0_0_0_3px_color-mix(in_oklch,var(--foreground)_10%,transparent)]" : "bg-background")}
              >
                <header className="flex items-center gap-2.5 px-4 pt-4 pb-3">
                  <h2 className="font-display text-lg tracking-[-0.01em] whitespace-nowrap xl:text-xl">{s.name}</h2>
                  <span className="bg-card text-muted-foreground grid min-w-7 place-items-center rounded-lg border px-1.5 py-0.5 text-xs tabular-nums">{list.length}</span>
                  {s.id === "closed" && (
                    <button type="button" onClick={() => setClosedOpen(false)} aria-label="Hide Closed" className="hover:bg-secondary ml-auto grid size-8 place-items-center rounded-full transition-colors">
                      <ChevronRight className="size-4" aria-hidden />
                    </button>
                  )}
                </header>
                <ul className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
                  {(list.length === 0 || target) && (
                    <li className={cn("rounded-xl border border-dashed px-4 py-5 text-center text-sm leading-relaxed transition-colors", target ? "border-foreground text-foreground font-medium" : "text-muted-foreground")}>{target ? `Drop to move to ${s.name}` : s.empty}</li>
                  )}
                  {list.map((c) => (
                    <li key={c.key} style={{ viewTransitionName: `track-${c.key}` }}>
                      <article
                        draggable
                        onDragStart={(e) => {
                          e.dataTransfer.setData("text/plain", c.key);
                          e.dataTransfer.effectAllowed = "move";
                          setDragging(c.key);
                        }}
                        onDragEnd={() => {
                          setDragging(null);
                          setOver(null);
                        }}
                        className={cn(
                          "group bg-card flex cursor-grab flex-col gap-3 rounded-xl border p-3.5 transition-[opacity,translate,box-shadow,border-color,rotate] duration-200 hover:-translate-y-0.5 hover:border-foreground/30 hover:shadow-[0_14px_30px_-20px_rgb(0_0_0/0.4)] active:cursor-grabbing",
                          dragging === c.key && "rotate-1 opacity-40",
                        )}
                        data-testid="tracker-card"
                      >
                        <button type="button" onClick={() => view_(c)} className="focus-visible:outline-ring flex flex-col gap-2.5 rounded-lg text-left focus-visible:outline-2 focus-visible:outline-offset-2">
                          <span className="flex w-full items-center gap-2.5">
                            <Tile name={c.company} />
                            <span className="min-w-0 flex-1 truncate font-semibold">{c.company}</span>
                            <GripVertical className="text-muted-foreground size-4 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
                          </span>
                          <span className="text-muted-foreground text-sm leading-snug">{c.title}</span>
                        </button>
                        <div className="relative flex min-h-8 items-center gap-2">
                          <p className="text-muted-foreground mr-auto truncate text-sm" data-testid="tracker-status">
                            {status(c)}
                          </p>
                          {s.id === "saved" ? <Bookmark className="size-4 shrink-0 fill-current" aria-label="Saved" /> : (c.kind === "match" || c.url) && <ArrowUpRight className="text-muted-foreground size-4 shrink-0" aria-hidden />}
                          {/* The stage menu lies over the foot of the card, and shows on hover or focus. */}
                          <span className="absolute inset-y-0 right-0 flex items-center">
                            <MoveMenu card={c} quiet onMove={(to) => void move(c.key, to)} onRemove={c.kind === "own" ? () => void remove(c) : undefined} />
                          </span>
                        </div>
                      </article>
                    </li>
                  ))}
                  {s.id === "applied" && !adding && <li>{addButton}</li>}
                </ul>
              </section>
            );
          })}
          {adding && (
            <AddForm
              onClose={() => setAdding(false)}
              onAdd={(c) => {
                setAdding(false);
                glide(() => setItems((list) => [c, ...(list ?? [])]));
              }}
            />
          )}
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6 sm:px-8">
          {shown.length === 0 ? (
            <p className="text-muted-foreground py-10 text-center">{q ? "Nothing on your tracker matches that search." : "Nothing here yet. Bookmark a pick and it shows up."}</p>
          ) : (
            <ul className="bg-card divide-y overflow-hidden rounded-2xl border" data-testid="tracker-list">
              {shown.map((c) => (
                <li key={c.key} className="hover:bg-secondary/50 flex items-center gap-4 px-4 py-3.5 transition-colors">
                  <button type="button" onClick={() => view_(c)} className="focus-visible:outline-ring flex min-w-0 flex-1 items-center gap-4 rounded-lg text-left focus-visible:outline-2 focus-visible:outline-offset-2">
                    <Tile name={c.company} />
                    <span className="min-w-0">
                      <span className="block truncate font-semibold">{c.title}</span>
                      <span className="text-muted-foreground block truncate text-sm">
                        {c.company}
                        {c.fit && ` · ${label(c.fit)}`}
                      </span>
                    </span>
                  </button>
                  <span className="text-muted-foreground hidden text-sm sm:block">{status(c)}</span>
                  <MoveMenu card={c} onMove={(to) => void move(c.key, to)} onRemove={c.kind === "own" ? () => void remove(c) : undefined} />
                </li>
              ))}
            </ul>
          )}
          <div className="mt-3 max-w-xs">{adding ? <AddForm onClose={() => setAdding(false)} onAdd={(c) => { setAdding(false); setItems((list) => [c, ...(list ?? [])]); }} /> : addButton}</div>
        </div>
      )}

      {open && <PicksPanel key={open.n} cards={panelCards} initial={open.id} onClose={() => setOpen(null)} />}
    </div>
  );
}

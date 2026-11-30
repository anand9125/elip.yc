"use client";

import { ArrowLeft, ChevronLeft, ChevronRight, List, Loader2, Maximize2, Minimize2, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { createPortal } from "react-dom";

import { ShortlistCard } from "@/components/company/shortlist";
import { browserApi } from "@/lib/api/client";
import { FIT_LABEL, anonymousHeader, canRequestIntro, isBuilding, latestIntroByProfile, type CompanyIntroduction, type ShortlistEntry, type ShortlistView } from "@/lib/api/companies";
import { cn } from "@/lib/utils";

/**
 * A role's shortlist inside the hiring chat: the people who fit, as a row of
 * cards to page through, the same way a job seeker sees "Your picks". A card
 * opens that person beside the conversation, with why they fit, what to
 * check, and the request for an introduction. Nobody is named: the cards
 * show what the role page shows.
 *
 * The shortlist is read fresh from the role (not from the tool result), so a
 * build that is still running is waited for and the cards appear when it ends.
 */
const POLL_MS = 2500;
const iconBtn = "hover:bg-card grid size-9 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-35";
const fitTone = (l?: string | null) => (l === "strong_fit" ? "bg-foreground text-background border-foreground" : "border-foreground/25");
const stripCite = (t: string) => t.replace(/\s*\[(profile|preference|job): ".*"\]\s*$/s, "");
const fit = (l: ShortlistEntry["label"]) => (l ? FIT_LABEL[l] : null);

/** No name and no photo: the person's place on the list stands in for a face. */
function Tile({ n, big = false }: { n: number; big?: boolean }) {
  return (
    <span aria-hidden className={cn("font-display bg-secondary grid shrink-0 place-items-center border tabular-nums", big ? "size-12 rounded-2xl text-2xl" : "size-11 rounded-xl text-xl")}>
      {n}
    </span>
  );
}

export function LivePeople({ roleId }: { roleId: string }) {
  const [view, setView] = React.useState<ShortlistView | null>(null);
  const [intros, setIntros] = React.useState<CompanyIntroduction[]>([]);
  const [failed, setFailed] = React.useState(false);

  React.useEffect(() => {
    let stop = false;
    let timer = 0;
    let tries = 0;
    const api = browserApi();
    async function load() {
      const [list, ints] = await Promise.all([
        api.GET("/api/companies/roles/{role_id}/shortlist", { params: { path: { role_id: roleId } } }),
        api.GET("/api/companies/introductions", { params: { query: { role_id: roleId } } }),
      ]);
      if (stop) return;
      if (!list.data) {
        // A slow or failed read is tried again for a while before giving up.
        tries += 1;
        if (tries > 20) return setFailed(true);
        timer = window.setTimeout(() => void load(), POLL_MS);
        return;
      }
      setView(list.data);
      if (ints.data) setIntros(ints.data);
      if (isBuilding(list.data.status)) timer = window.setTimeout(() => void load(), POLL_MS);
    }
    void load();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [roleId]);

  const rolePage = (
    <Link href={`/company/roles/${roleId}`} className="text-foreground font-medium underline underline-offset-4">
      Open the role
    </Link>
  );
  if (failed)
    return (
      <p className="text-muted-foreground text-sm" data-testid="people-none">
        The shortlist could not be read here. {rolePage}
      </p>
    );
  if (!view || isBuilding(view.status))
    return (
      <p role="status" className="msg-in text-muted-foreground flex items-center gap-2 text-sm" data-testid="people-running">
        <Loader2 className="size-4 animate-spin" aria-hidden /> Reading every profile for this role. This usually takes about a minute…
      </p>
    );
  const entries = view.entries ?? [];
  if (entries.length === 0)
    return (
      <p className="text-muted-foreground text-sm" data-testid="people-none">
        {view.status === "failed"
          ? "The search stopped with an error before it finished."
          : view.status === "none"
            ? "This role is not published yet, so nobody has been looked for."
            : "I read every profile and nobody fits this role well enough to show you yet. New people join every day."}{" "}
        {rolePage}
      </p>
    );
  return <People roleId={roleId} entries={entries} intros={intros} onIntro={(i) => setIntros((list) => [...list, i])} />;
}

function People({ roleId, entries, intros, onIntro }: { roleId: string; entries: ShortlistEntry[]; intros: CompanyIntroduction[]; onIntro: (intro: CompanyIntroduction) => void }) {
  const row = React.useRef<HTMLUListElement>(null);
  // The panel beside the chat: open on the list (id null) or on one person.
  const [panel, setPanel] = React.useState<{ id: string | null; n: number } | null>(null);
  const [edge, setEdge] = React.useState({ start: true, end: entries.length <= 2 });
  const onScroll = () => {
    const el = row.current;
    if (el) setEdge({ start: el.scrollLeft < 8, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 8 });
  };
  const page = (dir: 1 | -1) => row.current?.scrollBy({ left: dir * row.current.clientWidth * 0.8, behavior: "smooth" });
  const btn = "hover:bg-card grid size-9 place-items-center rounded-full border bg-background transition-colors disabled:opacity-40";
  return (
    <section aria-label="Your people" className="msg-in bg-secondary/60 overflow-hidden rounded-3xl border" data-testid="shortlist-card">
      <div className="flex items-center justify-between gap-3 px-5 py-3.5">
        <h3 className="font-display text-xl tracking-[-0.01em]">
          Your people <span className="text-muted-foreground font-sans text-sm">{entries.length}</span>
        </h3>
        <div className="flex gap-1.5">
          <button type="button" className={btn} aria-expanded={panel !== null} aria-label="Show everyone as a list" onClick={() => setPanel((p) => (p ? null : { id: null, n: 1 }))}>
            <List className="size-4" aria-hidden />
          </button>
          <button type="button" className={btn} aria-label="Previous people" disabled={edge.start} onClick={() => page(-1)}>
            <ChevronLeft className="size-4" aria-hidden />
          </button>
          <button type="button" className={btn} aria-label="Next people" disabled={edge.end} onClick={() => page(1)}>
            <ChevronRight className="size-4" aria-hidden />
          </button>
        </div>
      </div>
      <ul ref={row} onScroll={onScroll} className="flex snap-x snap-mandatory gap-2 overflow-x-auto px-2 pb-2 [scrollbar-width:none] [&>li]:w-[min(20rem,82%)] [&>li]:shrink-0 [&>li]:snap-start" aria-label="Shortlist">
        {entries.map((e, i) => {
          const { title, meta } = anonymousHeader(e.profile);
          return (
            <li key={e.profile.id}>
              <button
                type="button"
                onClick={() => setPanel((p) => ({ id: e.profile.id, n: (p?.n ?? 0) + 1 }))}
                className="msg-in bg-card hover:border-foreground/40 focus-visible:outline-ring flex h-full w-full flex-col gap-1.5 rounded-2xl border p-4 text-left text-sm transition-[border-color,translate,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_14px_30px_-20px_rgb(0_0_0/0.4)] focus-visible:outline-2"
                data-testid="person-result"
              >
                <span className="flex flex-wrap items-center gap-2">
                  <Tile n={i + 1} />
                  <span className="text-muted-foreground min-w-0 flex-1 truncate text-sm">{meta}</span>
                  {fit(e.label) && <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", fitTone(e.label))}>{fit(e.label)}</span>}
                </span>
                <span className="line-clamp-2 text-base font-semibold">{title}</span>
                <span className="text-muted-foreground line-clamp-2 text-sm leading-relaxed">{stripCite(e.headline_reason)}</span>
              </button>
            </li>
          );
        })}
      </ul>
      {panel && <PeoplePanel key={panel.n} roleId={roleId} entries={entries} intros={intros} initial={panel.id} onIntro={onIntro} onClose={() => setPanel(null)} />}
    </section>
  );
}

/** Everyone on the shortlist, docked beside the conversation; a row opens that person in the same panel. */
function PeoplePanel({ roleId, entries, intros, initial, onIntro, onClose }: { roleId: string; entries: ShortlistEntry[]; intros: CompanyIntroduction[]; initial: string | null; onIntro: (intro: CompanyIntroduction) => void; onClose: () => void }) {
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
  if (!slot) return null;

  const latest = latestIntroByProfile(intros);
  const at = openId ? entries.findIndex((e) => e.profile.id === openId) : -1;
  const current = at >= 0 ? entries[at] : undefined;
  const strong = entries.filter((e) => e.label === "strong_fit").length;
  const asked = entries.filter((e) => latest.has(e.profile.id)).length;

  return createPortal(
    <div
      role="complementary"
      aria-label="Your people"
      data-testid="people-panel"
      className={cn("panel-in bg-secondary flex flex-col overflow-hidden", wide || slot === document.body ? "fixed inset-3 z-50 rounded-3xl border shadow-[0_30px_70px_-30px_rgb(0_0_0/0.45)]" : "h-full max-lg:fixed max-lg:inset-0 max-lg:z-50")}
    >
      <div className="flex items-center gap-1 px-4 pt-4 pb-3">
        {current ? (
          <>
            <button type="button" onClick={() => setOpenId(null)} aria-label="Back to your people" className={iconBtn}>
              <ArrowLeft className="size-4" aria-hidden />
            </button>
            <p className="mr-auto min-w-0 truncate pl-1 text-sm">
              <button type="button" onClick={() => setOpenId(null)} className="text-muted-foreground hover:text-foreground">
                Your people
              </button>
              <span className="text-muted-foreground px-2">/</span>
              <span className="font-medium">Person {at + 1}</span>
            </p>
            <span className="text-muted-foreground px-1 text-sm tabular-nums">
              {at + 1} of {entries.length}
            </span>
            <button type="button" onClick={() => setOpenId(entries[at - 1]!.profile.id)} disabled={at === 0} aria-label="Previous person" className={iconBtn}>
              <ChevronLeft className="size-4" aria-hidden />
            </button>
            <button type="button" onClick={() => setOpenId(entries[at + 1]!.profile.id)} disabled={at >= entries.length - 1} aria-label="Next person" className={iconBtn}>
              <ChevronRight className="size-4" aria-hidden />
            </button>
          </>
        ) : (
          <h3 className="font-display mr-auto pl-2 text-3xl leading-none tracking-[-0.02em]">Your people</h3>
        )}
        <button type="button" onClick={() => setWide((w) => !w)} aria-label={wide ? "Make the panel smaller" : "Make the panel larger"} className={cn(iconBtn, "max-lg:hidden")}>
          {wide ? <Minimize2 className="size-4" aria-hidden /> : <Maximize2 className="size-4" aria-hidden />}
        </button>
        <button ref={closeRef} type="button" onClick={onClose} aria-label="Close your people" className={iconBtn}>
          <X className="size-4" aria-hidden />
        </button>
      </div>

      {current ? (
        <div key={current.profile.id} className="panel-fade mx-3 mb-3 min-h-0 flex-1 overflow-y-auto">
          <ShortlistCard roleId={roleId} entry={current} intro={latest.get(current.profile.id)} canRequest={canRequestIntro(latest.get(current.profile.id))} onIntro={onIntro} />
        </div>
      ) : (
        <>
          <p className="text-muted-foreground px-6 pb-3 text-sm">
            {entries.length} {entries.length === 1 ? "person" : "people"}
            {strong > 0 && ` · ${strong} strong ${strong === 1 ? "fit" : "fits"}`}
            {asked > 0 && ` · ${asked} asked`}. Nobody is named until they accept an introduction.
          </p>
          <ul className="cascade bg-card mx-3 mb-3 min-h-0 flex-1 divide-y overflow-y-auto rounded-2xl border">
            {entries.map((e, i) => {
              const { title, meta } = anonymousHeader(e.profile);
              return (
                <li key={e.profile.id} style={{ "--n": i } as React.CSSProperties}>
                  <button type="button" onClick={() => setOpenId(e.profile.id)} className="hover:bg-secondary/60 focus-visible:outline-ring grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 px-4 py-4 text-left transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2">
                    <Tile n={i + 1} />
                    <span className="min-w-0">
                      <span className="block truncate font-semibold">{title}</span>
                      <span className="text-muted-foreground block truncate text-sm">{[meta, latest.has(e.profile.id) ? "Introduction asked" : null].filter(Boolean).join(" · ")}</span>
                    </span>
                    {fit(e.label) && <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", fitTone(e.label))}>{fit(e.label)}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
          <Link href={`/company/roles/${roleId}`} className="text-muted-foreground hover:text-foreground mx-6 mb-4 text-sm font-medium underline underline-offset-4">
            Open the role page
          </Link>
        </>
      )}
    </div>,
    slot,
  );
}

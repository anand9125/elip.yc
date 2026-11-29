"use client";

import { useEffect, useState } from "react";

/**
 * The picture beside the sign-in form: rows of postings streaming past on a
 * tilted table, out of focus, while a reading frame in the middle pulls one
 * out at a time and says what happens to it: kept, or set aside with the rule
 * that removed it. All example data; the motion is CSS (see globals.css).
 */
const TITLES = ["Backend Engineer", "Product Designer", "Data Analyst", "Platform Engineer", "iOS Engineer", "QA Lead", "Staff Engineer", "Frontend Engineer", "Security Engineer", "Data Engineer", "DevOps Engineer", "Support Engineer", "Engineering Manager", "Android Engineer", "Technical Writer", "Solutions Engineer"];
const COMPANIES = ["Northwind", "Brightside", "Fernhill", "Arden", "Harborline", "Marlowe", "Opal", "Verity", "Pinecrest", "Saltbox", "Alder", "Foxglove", "Tidewater", "Larkspur", "Ironwood", "Halyard", "Juniper", "Sorrel"];
const PLACES = ["Remote", "Bengaluru", "Pune", "Remote (India)", "Hyderabad", "Gurugram", "Mumbai", "Chennai"];

/** Row r, card c: a fixed pick, so the server and the browser draw the same table. */
const card = (r: number, c: number) => ({
  title: TITLES[(r * 5 + c * 3) % TITLES.length]!,
  company: COMPANIES[(r * 7 + c * 5) % COMPANIES.length]!,
  place: PLACES[(r * 3 + c) % PLACES.length]!,
});

const ROWS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
const PER_ROW = 9;

const PICKS = [
  { title: "Senior Backend Engineer", company: "Northwind", place: "Remote (India)", kept: true, verdict: "Worth your morning" },
  { title: "Platform Engineer", company: "Brightside", place: "Bengaluru", kept: false, verdict: "Set aside: Remote only" },
  { title: "Payments Platform Engineer", company: "Arden", place: "Remote (India)", kept: true, verdict: "Worth your morning" },
  { title: "Backend Engineer", company: "Coinly", place: "Remote", kept: false, verdict: "Set aside: No crypto companies" },
  { title: "Engineering Manager", company: "Harborline", place: "Remote (India)", kept: true, verdict: "Worth your morning" },
];

function Tile({ title, company, place }: { title: string; company: string; place: string }) {
  return (
    <div className="bg-card flex w-60 shrink-0 items-center gap-3 rounded-xl border px-3.5 py-3">
      <span className="font-display bg-secondary grid size-9 shrink-0 place-items-center rounded-lg border text-base">{company[0]}</span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-semibold">{title}</span>
        <span className="text-muted-foreground block truncate text-xs">
          {company} · {place}
        </span>
      </span>
    </div>
  );
}

export function PostingStream() {
  const [pick, setPick] = useState(0);
  const [read, setRead] = useState(164);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const next = window.setInterval(() => setPick((p) => (p + 1) % PICKS.length), 3200);
    const count = window.setInterval(() => setRead((n) => (n >= 312 ? 164 : n + 1)), 420);
    return () => {
      window.clearInterval(next);
      window.clearInterval(count);
    };
  }, []);

  const p = PICKS[pick]!;

  return (
    <div className="relative size-full min-h-56 overflow-hidden" aria-hidden>
      {/* The table of postings, tilted away and drifting; soft at the far and near edges. */}
      <div className="stream-fade absolute inset-0 [perspective:1100px]">
        <div className="absolute top-1/2 left-1/2 flex w-max [transform:translate(-50%,-50%)_rotateX(56deg)_rotateZ(-7deg)_scale(1.25)] flex-col gap-5 blur-[1.5px]">
          {ROWS.map((r) => (
            <div key={r} className={`stream-row flex w-max gap-5 ${r % 2 ? "stream-rev" : ""}`} style={{ "--d": `${46 + ((r * 13) % 34)}s` } as React.CSSProperties}>
              {[0, 1].flatMap((half) => Array.from({ length: PER_ROW }, (_, c) => <Tile key={`${half}-${c}`} {...card(r, c)} />))}
            </div>
          ))}
        </div>
      </div>

      {/* The reading frame, and what it has read so far. */}
      <div className="absolute top-1/2 left-1/2 flex -translate-x-1/2 -translate-y-[calc(50%+4.5rem)] flex-col items-center gap-2">
        <p className="bg-card inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs whitespace-nowrap shadow-sm">
          <span className="stream-dot bg-foreground size-1.5 rounded-full" />
          <span className="text-muted-foreground">Reading today&apos;s roles</span>
          <span className="font-semibold tabular-nums">{read}</span>
        </p>
        <div className="stream-frame border-foreground h-16 w-56 rounded-2xl border-2" />
      </div>

      {/* One posting pulled out, in focus, with what happens to it. */}
      <div className="absolute top-1/2 left-1/2 w-[min(20rem,calc(100%-2rem))] -translate-x-1/2 translate-y-2">
        <div key={pick} className="pick-in bg-card rounded-2xl border p-4 shadow-[0_24px_50px_-28px_rgb(0_0_0/0.45)]">
          <div className="flex items-center gap-3">
            <span className="font-display bg-secondary grid size-11 shrink-0 place-items-center rounded-xl border text-xl">{p.company[0]}</span>
            <span className="min-w-0">
              <span className={`block truncate font-semibold ${p.kept ? "" : "text-muted-foreground line-through decoration-foreground/40"}`}>{p.title}</span>
              <span className="text-muted-foreground block truncate text-sm">
                {p.company} · {p.place}
              </span>
            </span>
          </div>
          <p className={`mt-3 inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${p.kept ? "bg-foreground text-background border-foreground" : "border-foreground/30"}`}>{p.verdict}</p>
        </div>
      </div>
    </div>
  );
}

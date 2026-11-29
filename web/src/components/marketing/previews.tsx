import { Ban, Check, CircleHelp, MapPin, X } from "lucide-react";

/**
 * Faithful renderings of app screens, with example data, for the public
 * pages. They copy the app's markup and tokens (matches-view.tsx,
 * tailoring/review.tsx, the company shortlist) but are static: no data, no
 * client code, nothing to load.
 */
const frame = "bg-card text-card-foreground rounded-xl border p-4 shadow-sm sm:p-5";
const badge = "inline-flex w-fit items-center rounded-md border px-2 py-0.5 text-xs font-medium whitespace-nowrap";

export function MatchPreview() {
  return (
    <div className={frame} data-testid="preview-match">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted-foreground">Northwind</span>
        <span className={`${badge} bg-foreground text-background border-foreground`}>Strong fit</span>
      </div>
      <h3 className="mt-1 text-base font-semibold">Senior Backend Engineer</h3>
      <p className="text-muted-foreground flex items-center gap-1 text-sm">
        <MapPin className="size-3.5" aria-hidden /> Remote (India)
      </p>
      <p className="mt-3 text-sm">Six years of payment APIs, and they want someone to own the ledger.</p>
      <div className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
        <div>
          <h4 className="mb-1 font-medium">Why it fits</h4>
          <ul className="list-disc space-y-1 pl-5">
            <li>
              Built payment APIs for six years{" "}
              <q className="text-muted-foreground">led the payouts API at Razorpay</q>
            </li>
            <li>Has run Postgres at scale</li>
          </ul>
        </div>
        <div>
          <h4 className="mb-1 font-medium">What might be missing</h4>
          <ul className="list-disc space-y-1 pl-5">
            <li>No Kafka in production</li>
          </ul>
          <p className="text-muted-foreground mt-3 flex items-center gap-1">
            <CircleHelp className="size-3.5" aria-hidden /> Check before you apply: the team&apos;s overlap hours
          </p>
        </div>
      </div>
    </div>
  );
}

const SET_ASIDE = [
  { rule: "No crypto companies", items: [["Backend Engineer", "Coinly", "Crypto exchange"]] },
  {
    rule: "Remote only",
    items: [
      ["Platform Engineer", "Brightside", "On site, 5 days a week"],
      ["Staff Engineer", "Fernhill", "Hybrid, 3 days in Pune"],
    ],
  },
];

export function SetAsidePreview() {
  return (
    <div className="flex flex-col gap-5" data-testid="preview-set-aside">
      {SET_ASIDE.map((g) => (
        <section key={g.rule} className="flex flex-col gap-2">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Ban className="text-destructive size-4" aria-hidden /> Your dealbreaker: “{g.rule}”{" "}
            <span className="text-muted-foreground font-normal">({g.items.length})</span>
          </h3>
          <ul className="flex flex-col divide-y rounded-lg border">
            {g.items.map(([title, company, why]) => (
              <li key={title} className="bg-card flex flex-col gap-1 p-3 text-sm sm:flex-row sm:items-baseline sm:gap-4">
                <div className="min-w-0 flex-1">
                  <span className="font-medium">{title}</span> <span className="text-muted-foreground">at {company}</span>
                </div>
                <div className="text-muted-foreground sm:text-right">{why}</div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function DiffPreview() {
  return (
    <div className={frame} data-testid="preview-diff">
      <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">Experience · Razorpay</p>
      <div className="mt-3 flex flex-col gap-2 text-sm leading-relaxed">
        <p>
          <span className="sr-only">Before: </span>
          <del className="bg-destructive/15 decoration-destructive/60 rounded-sm px-0.5">Worked on payments backend.</del>
        </p>
        <p>
          <span className="sr-only">After: </span>
          <ins className="bg-success/15 rounded-sm px-0.5 no-underline">Built the payments ledger API that settles 2M transactions a day.</ins>
        </p>
      </div>
      <p className="text-muted-foreground mt-3 text-xs">Why: the posting asks for ledger experience; your resume says it further down.</p>
      <div className="mt-4 flex gap-2" aria-hidden>
        <span className="inline-flex items-center gap-1 rounded-md border px-3 py-1.5 text-sm">
          <X className="size-4" /> Reject
        </span>
        <span className="bg-primary text-primary-foreground inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-sm">
          <Check className="size-4" /> Accept
        </span>
      </div>
    </div>
  );
}

export function ShortlistPreview() {
  return (
    <div className={frame} data-testid="preview-shortlist">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className={`${badge} bg-foreground text-background border-foreground`}>Strong fit</span>
        <span className="text-muted-foreground">Backend engineer · 6 years · Bengaluru</span>
      </div>
      <p className="mt-3 text-sm font-medium">Built a ledger from scratch and led the team that runs it.</p>
      <div className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
        <div>
          <h4 className="mb-1 font-medium">Why they fit</h4>
          <ul className="list-disc space-y-1 pl-5">
            <li>Six years on payment systems</li>
            <li>Led a team of four</li>
          </ul>
          <h4 className="mt-3 mb-1 font-medium">What might be missing</h4>
          <ul className="list-disc space-y-1 pl-5">
            <li>No Go experience</li>
          </ul>
        </div>
        <div>
          <h4 className="mb-1 font-medium">Why the role might appeal</h4>
          <p>A new ledger, built from scratch, and a smaller team.</p>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3" aria-hidden>
        <span className="bg-primary text-primary-foreground rounded-md px-3 py-1.5 text-sm">Ask for an introduction</span>
        <span className="text-muted-foreground text-xs">Name and contact details after they say yes</span>
      </div>
    </div>
  );
}

export const PREVIEWS = {
  match: MatchPreview,
  "set-aside": SetAsidePreview,
  diff: DiffPreview,
  shortlist: ShortlistPreview,
} as const;

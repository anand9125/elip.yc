"use client";

import { AlertTriangle, ChevronRight, FileText, Loader2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { listMine, type TailoredResumeSummary } from "@/lib/api/tailoring";
import { formatDate } from "@/lib/format";

type State =
  | { kind: "loading" }
  | { kind: "error" }
  | { kind: "ready"; drafts: TailoredResumeSummary[] };

/** The person's tailored resumes, newest first, on the Resume route. */
export function TailoredList() {
  const [state, setState] = React.useState<State>({ kind: "loading" });
  React.useEffect(() => {
    void (async () => {
      const mine = await listMine();
      if (!mine) {
        setState({ kind: "error" });
        return;
      }
      setState({ kind: "ready", drafts: mine.drafts });
    })();
  }, []);

  return (
    <section id="tailored" aria-labelledby="tailored-title" className="flex scroll-mt-6 flex-col gap-3" data-testid="tailored-list">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h3 id="tailored-title" className="font-medium">
          Tailored for a job
        </h3>
        <p className="text-muted-foreground text-sm">A copy reworded for one job. You approve every change.</p>
      </div>
      {state.kind === "loading" && (
        <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
          <Loader2 className="size-4 animate-spin" /> Loading…
        </p>
      )}
      {state.kind === "error" && (
        <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
          <AlertTriangle className="size-4" /> Your tailored resumes could not be loaded. Reload to try again.
        </p>
      )}
      {state.kind === "ready" && state.drafts.length === 0 && (
        <p className="text-muted-foreground rounded-2xl border border-dashed p-5 text-sm">
          None yet. Open a pick and press “Tailor my resume”, or ask in{" "}
          <Link href="/chat" className="text-foreground font-medium underline underline-offset-4">
            Chat
          </Link>
          .
        </p>
      )}
      {state.kind === "ready" && state.drafts.length > 0 && (
        <ul className="cascade grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {state.drafts.map((d, i) => (
            <li key={d.id} className="min-w-0" style={{ "--n": i } as React.CSSProperties}>
              <Link
                href={`/resume/tailored/${d.id}`}
                className="group bg-card hover:border-foreground/40 focus-visible:outline-ring flex h-full items-start gap-4 rounded-2xl border p-4 transition-[border-color,translate,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_14px_30px_-20px_rgb(0_0_0/0.4)] focus-visible:outline-2"
                data-testid="tailored-item"
              >
                <span aria-hidden className="bg-secondary grid h-14 w-11 shrink-0 place-items-center rounded-lg border">
                  <FileText className="size-5" />
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="truncate font-semibold">{d.job_title ?? "A job that is no longer listed"}</span>
                  <span className="text-muted-foreground truncate text-sm">
                    {d.company_name ? `${d.company_name} · ` : ""}
                    {formatDate(d.created_at)}
                  </span>
                  <span className="mt-1.5 flex items-center justify-between gap-2">
                    <StatusBadge draft={d} />
                    <ChevronRight className="text-muted-foreground size-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden />
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function StatusBadge({ draft }: { draft: TailoredResumeSummary }) {
  if (draft.applied) return <Badge variant="success">Applied</Badge>;
  if (draft.status === "approved") return <Badge variant="success">Approved</Badge>;
  if (draft.status === "rejected") return <Badge variant="secondary">Discarded</Badge>;
  if (draft.draft_status === "failed") return <Badge variant="destructive">Failed</Badge>;
  if (draft.draft_status !== "done") return <Badge variant="outline">Writing…</Badge>;
  return <Badge variant="outline">To review</Badge>;
}

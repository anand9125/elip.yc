"use client";

import { AlertTriangle, ChevronRight, FileText, Loader2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { listMine, type TailoredResumeSummary } from "@/lib/api/tailoring";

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
    <section id="tailored" aria-labelledby="tailored-title" className="flex scroll-mt-6 flex-col gap-3 border-t pt-8" data-testid="tailored-list">
      <div>
        <h2 id="tailored-title" className="text-lg font-semibold">
          Tailored resumes
        </h2>
        <p className="text-muted-foreground text-sm">A copy of your resume reworded for one job. You approve every change.</p>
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
        <p className="text-muted-foreground text-sm">
          None yet. Open a match and press “Tailor my resume”, or ask in{" "}
          <Link href="/chat" className="text-primary underline underline-offset-4">
            Chat
          </Link>
          .
        </p>
      )}
      {state.kind === "ready" && state.drafts.length > 0 && (
        <ul className="flex flex-col divide-y rounded-lg border">
          {state.drafts.map((d) => {
            return (
              <li key={d.id}>
                <Link href={`/resume/tailored/${d.id}`} className="bg-card hover:bg-secondary/50 focus-visible:outline-ring flex items-center gap-3 p-3 text-sm focus-visible:outline-2" data-testid="tailored-item">
                  <FileText className="text-muted-foreground size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{d.job_title ?? "A job that is no longer listed"}</span>
                    <span className="text-muted-foreground block truncate text-xs">
                      {d.company_name ? `${d.company_name} · ` : ""}
                      {new Date(d.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}
                    </span>
                  </span>
                  <StatusBadge draft={d} />
                  <ChevronRight className="text-muted-foreground size-4" aria-hidden />
                </Link>
              </li>
            );
          })}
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

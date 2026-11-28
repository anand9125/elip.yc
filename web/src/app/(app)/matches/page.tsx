import { Sparkles } from "lucide-react";
import type { Metadata } from "next";

import { EmptyState, PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Matches" };

export default function MatchesPage() {
  return (
    <>
      <PageHeader title="Matches" description="Jobs picked for you, with the reasons." />
      <PageBody>
        <EmptyState
          icon={Sparkles}
          title="No matches yet"
          action={{ href: "/resume", label: "Add your resume" }}
        >
          <p>
            Each match will show why the job fits you, what might be missing, and what to check
            before you apply. Jobs that break one of your rules never appear.
          </p>
          <p>Matches are found once your resume is in and you have said what you are looking for.</p>
        </EmptyState>
      </PageBody>
    </>
  );
}

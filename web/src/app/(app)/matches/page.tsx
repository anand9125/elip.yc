import type { Metadata } from "next";

import { MatchesView } from "@/components/matches/matches-view";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Matches" };

export default function MatchesPage() {
  return (
    <>
      <PageHeader title="Matches" description="Jobs picked for you, with the reasons. Jobs that break one of your rules never appear here." />
      <PageBody className="max-w-5xl">
        <MatchesView />
      </PageBody>
    </>
  );
}

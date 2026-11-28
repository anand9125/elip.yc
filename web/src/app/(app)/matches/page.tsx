import type { Metadata } from "next";

import { MatchesView } from "@/components/matches/matches-view";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Matches" };

export default async function MatchesPage({ searchParams }: PageProps<"/matches">) {
  const params = await searchParams;
  const only = typeof params.only === "string" ? params.only.split(",").filter(Boolean) : undefined;
  const focus = typeof params.match === "string" && params.match ? params.match : undefined;
  const digest = typeof params.digest === "string" && params.digest ? params.digest : undefined;
  return (
    <>
      <PageHeader title="Matches" description="Jobs picked for you, with the reasons. Jobs that break one of your rules never appear here." />
      <PageBody className="max-w-5xl">
        <MatchesView only={only} digestDate={digest} focus={focus} />
      </PageBody>
    </>
  );
}

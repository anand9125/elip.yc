import { redirect } from "next/navigation";

/** A match's own address (the morning email links here): the list, opened at that match. */
export default async function MatchPage({ params }: PageProps<"/matches/[id]">) {
  const { id } = await params;
  redirect(`/matches?match=${encodeURIComponent(id)}`);
}

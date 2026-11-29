import type { Metadata } from "next";

import { RespondByLink } from "@/components/introductions/respond";
import { PublicShell } from "@/components/shell/brand";

export const metadata: Metadata = { title: "Introduction request" };

/** Opened from the email, signed in or not. The token is the proof; nothing happens until the person confirms. */
export default async function RespondPage({ searchParams }: PageProps<"/introductions/respond">) {
  const params = await searchParams;
  const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? null;
  const token = one(params.token);
  const raw = one(params.action);
  const action = raw === "accept" || raw === "decline" ? raw : null;
  return (
    <PublicShell width="max-w-2xl">
      <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">An introduction request</h1>
      <RespondByLink token={token} action={action} />
    </PublicShell>
  );
}

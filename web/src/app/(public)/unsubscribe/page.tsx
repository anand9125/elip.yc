import type { Metadata } from "next";

import { PublicShell } from "@/components/shell/brand";
import { UnsubscribeConfirm } from "@/components/settings/unsubscribe";

export const metadata: Metadata = { title: "Stop the morning email", robots: { index: false } };

/** Opened from the morning email's footer. Nothing changes until the person confirms. */
export default async function UnsubscribePage({ searchParams }: PageProps<"/unsubscribe">) {
  const params = await searchParams;
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return (
    <PublicShell width="max-w-xl">
      <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">Stop the morning email?</h1>
      <UnsubscribeConfirm token={token ?? null} />
    </PublicShell>
  );
}

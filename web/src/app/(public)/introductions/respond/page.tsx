import type { Metadata } from "next";

import { RespondByLink } from "@/components/introductions/respond";
import { Brand } from "@/components/shell/brand";

export const metadata: Metadata = { title: "Introduction request" };

/** Opened from the email, signed in or not. The token is the proof; nothing happens until the person confirms. */
export default async function RespondPage({ searchParams }: PageProps<"/introductions/respond">) {
  const params = await searchParams;
  const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? null;
  const token = one(params.token);
  const raw = one(params.action);
  const action = raw === "accept" || raw === "decline" ? raw : null;
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex h-14 items-center border-b px-4 sm:px-8">
        <Brand />
      </header>
      <main id="main" className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-4 px-4 py-6 sm:py-10">
        <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">An introduction request</h1>
        <RespondByLink token={token} action={action} />
      </main>
    </div>
  );
}

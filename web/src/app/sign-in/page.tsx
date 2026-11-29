import type { Metadata } from "next";
import * as React from "react";
import { redirect } from "next/navigation";

import { SignInForm } from "@/components/auth/sign-in-form";
import { Brand } from "@/components/shell/brand";
import { getProviders, getSession } from "@/lib/api/server";
import { productTagline } from "@/lib/config";
import { safeNext } from "@/lib/paths";

export const metadata: Metadata = { title: "Sign in" };

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const params = await searchParams;
  const next = safeNext(params.next);
  const [session, providers] = await Promise.all([getSession(), getProviders()]);
  if (session.state === "signed-in") redirect(next);
  const error = typeof params.error === "string" ? params.error : undefined;
  const deleted = params.deleted === "1";
  // The tagline, with its last three words in the italic.
  const words = productTagline.split(" ");
  const lead = words.slice(0, -3);
  const tail = words.slice(-3);

  return (
    <main className="light-only grid min-h-dvh lg:grid-cols-2">
      {/* The black half: the name and what the product is, in the display serif. */}
      <aside className="bg-ink text-ink-foreground relative hidden flex-col justify-between overflow-clip p-12 lg:flex xl:p-16">
        <div className="[&_a]:text-ink-foreground [&_a>span:first-child]:bg-ink-foreground [&_a>span:first-child]:text-ink">
          <Brand />
        </div>
        <p className="rise font-display max-w-[12ch] text-[clamp(3rem,5.4vw,5.5rem)] leading-[0.98] tracking-[-0.03em] text-balance">
          {lead.map((w, i) => (
            <React.Fragment key={i}>
              <span style={{ "--i": i } as React.CSSProperties}>{w}</span>{" "}
            </React.Fragment>
          ))}
          <em className="rise">
            {tail.map((w, i) => (
              <React.Fragment key={i}>
                <span style={{ "--i": lead.length + i } as React.CSSProperties}>{w}</span>{" "}
              </React.Fragment>
            ))}
          </em>
        </p>
        <p className="text-ink-muted max-w-[40ch] text-lg leading-relaxed">Free for job seekers. Companies pay only on a hire.</p>
      </aside>

      <div className="flex min-h-dvh flex-col">
        <header className="px-4 py-5 sm:px-8 lg:invisible">
          <Brand />
        </header>
        <div className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:items-center sm:pt-0">
          <div className="note-rise w-full max-w-sm">
            {deleted && (
              <p role="status" className="bg-secondary mb-5 rounded-md p-3 text-sm" data-testid="account-deleted">
                Your account and everything about it has been deleted. You have been signed out everywhere.
              </p>
            )}
            <SignInForm next={next} googleEnabled={providers.google} initialError={error} />
            {session.state === "unavailable" && (
              <p role="status" className="text-muted-foreground mt-2 text-xs">
                We are having trouble reaching the server. Sign-in may not work right now.
              </p>
            )}
          </div>
        </div>
        <footer className="text-muted-foreground px-4 pb-6 text-center text-xs sm:px-8 lg:hidden">{productTagline}</footer>
      </div>
    </main>
  );
}

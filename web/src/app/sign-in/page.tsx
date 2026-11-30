import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { SamplePanel } from "@/components/auth/sample-panel";
import { SignInForm } from "@/components/auth/sign-in-form";
import { getProviders, getSession } from "@/lib/api/server";
import { Brand } from "@/components/shell/brand";
import { productName } from "@/lib/config";
import { safeNext } from "@/lib/paths";

export const metadata: Metadata = { title: "Sign in" };

const CODE = "I will email you a six-digit code. No password needed.";

/** One page signs people in and creates accounts; the words fit who is arriving. `italic`: how many closing words of the heading are set in italic. */
const INTENTS = {
  seeker: { heading: `Welcome to ${productName}.`, italic: 1, help: `What is your email? ${CODE} If you already have an account, the same code signs you in.` },
  company: { heading: "Ask for access.", italic: 1, help: `What is your work email? ${CODE} Each request is reviewed before roles can be added.` },
  back: { heading: `Sign in to ${productName}.`, italic: 2, help: `What is your email? ${CODE} New here? The same code creates your account.` },
};

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const params = await searchParams;
  const next = safeNext(params.next);
  const [session, providers] = await Promise.all([getSession(), getProviders()]);
  if (session.state === "signed-in") redirect(next);
  const error = typeof params.error === "string" ? params.error : undefined;
  const deleted = params.deleted === "1";
  // Who is arriving decides the words: a new job seeker, a company, or someone coming back.
  const hiring = next.startsWith("/company") || next.startsWith("/hire");
  const intent = next.startsWith("/welcome") ? INTENTS.seeker : hiring ? INTENTS.company : INTENTS.back;
  const other = hiring ? { label: "Looking for work?", href: "/sign-in?next=%2Fwelcome" } : { label: "Hiring?", href: "/sign-in?next=%2Fcompany" };

  return (
    <main className="light-only grid min-h-dvh gap-3 p-3 lg:h-dvh lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)] lg:grid-rows-[minmax(0,1fr)]">
      {/* The same frame as the first-run setup: the words on the left, a card on the right. */}
      <div className="flex min-h-0 flex-col">
        <header className="flex items-center justify-between gap-4 px-2 py-2 sm:px-6 sm:py-4">
          <Brand href="/home" />
          <Link href={other.href} className="bg-foreground text-background hover:bg-foreground/85 group inline-flex min-h-11 items-center gap-1.5 rounded-full px-5 text-sm font-medium transition-colors">
            {other.label}
            <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-0.5" aria-hidden />
          </Link>
        </header>
        <div className="bg-border mx-2 h-0.5 rounded-full sm:mx-6" aria-hidden />

        <div className="flex min-h-0 flex-1 justify-center overflow-y-auto px-2 py-8 sm:px-6 lg:items-center">
          <div className="w-full max-w-xl lg:my-auto">
            {deleted && (
              <p role="status" className="bg-secondary mb-6 rounded-2xl border p-4 text-base" data-testid="account-deleted">
                Your account and everything about it has been deleted. You have been signed out everywhere.
              </p>
            )}
            <SignInForm next={next} googleEnabled={providers.google} initialError={error} heading={intent.heading} italic={intent.italic} help={intent.help} />
            {session.state === "unavailable" && (
              <p role="status" className="text-muted-foreground mt-2 text-sm">
                We are having trouble reaching the server. Sign-in may not work right now.
              </p>
            )}
          </div>
        </div>

        <footer className="text-muted-foreground flex gap-5 px-2 pb-3 text-sm sm:px-6">
          {[
            ["/terms", "Terms"],
            ["/privacy", "Privacy"],
            ["/questions", "Questions"],
          ].map(([href, label]) => (
            <Link key={href} href={href!} className="hover:text-foreground inline-flex min-h-11 items-center rounded-sm underline-offset-4 hover:underline">
              {label}
            </Link>
          ))}
        </footer>
      </div>

      <SamplePanel kind={hiring ? "company" : "seeker"} />
    </main>
  );
}

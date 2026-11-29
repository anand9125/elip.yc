import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import * as React from "react";

import { OnboardingVideo } from "@/components/auth/onboarding-video";
import { SignInForm } from "@/components/auth/sign-in-form";
import { Tilt } from "@/components/auth/tilt";
import { Brand } from "@/components/shell/brand";
import { getProviders, getSession } from "@/lib/api/server";
import { productName, productTagline } from "@/lib/config";
import { safeNext } from "@/lib/paths";

export const metadata: Metadata = { title: "Sign in" };

const CODE = "We will email you a six-digit code. No password needed.";

/** One page signs people in and creates accounts; the words fit who is arriving. `italic`: how many closing words of the line are set in italic. */
const INTENTS = {
  seeker: { line: "Only the jobs worth your morning.", italic: 2, heading: `Welcome to ${productName}`, help: `${CODE} Already have an account? The same code signs you in.` },
  company: { line: "A short list, with the reasons.", italic: 2, heading: "Ask for access", help: `Use your work email. ${CODE} We review each request before roles can be added.` },
  back: { line: productTagline, italic: 3, heading: "Sign in", help: `${CODE} New here? The same code creates your account.` },
};

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const params = await searchParams;
  const next = safeNext(params.next);
  const [session, providers] = await Promise.all([getSession(), getProviders()]);
  if (session.state === "signed-in") redirect(next);
  const error = typeof params.error === "string" ? params.error : undefined;
  const deleted = params.deleted === "1";
  // Who is arriving decides the words: a new job seeker, a company, or someone coming back.
  const hiring = next.startsWith("/company");
  const intent = next.startsWith("/resume") ? INTENTS.seeker : hiring ? INTENTS.company : INTENTS.back;
  const words = intent.line.split(" ");
  const lead = words.slice(0, -intent.italic).join(" ");
  const tail = words.slice(-intent.italic).join(" ");
  const other = hiring ? { label: "Looking for work?", href: "/sign-in?next=%2Fresume" } : { label: "Hiring?", href: "/sign-in?next=%2Fcompany" };

  return (
    <main className="light-only grid min-h-dvh gap-3 p-3 lg:h-dvh lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] lg:grid-rows-[minmax(0,1fr)]">
      {/* The picture: the onboarding film, with the drawn scene behind it as a fallback. */}
      <section className="panel-open bg-secondary relative flex min-h-64 flex-col overflow-hidden rounded-3xl [perspective:1400px] lg:min-h-0">
        <div className="absolute top-0 left-0 z-10 p-5 sm:p-7">
          <Brand href="/home" />
        </div>
        <Tilt className="relative min-h-64 flex-1">
          <OnboardingVideo />
        </Tilt>
        <div className="relative hidden items-end justify-between gap-6 p-7 lg:flex xl:p-9">
          <p className="rise font-display max-w-[16ch] text-4xl leading-[1.02] tracking-[-0.025em] text-balance xl:text-5xl">
            {lead.split(" ").map((w, i) => (
              <React.Fragment key={i}>
                <span style={{ "--i": i + 4 } as React.CSSProperties}>{w}</span>{" "}
              </React.Fragment>
            ))}
            <em className="rise">
              {tail.split(" ").map((w, i) => (
                <React.Fragment key={i}>
                  <span style={{ "--i": i + 4 + lead.split(" ").length } as React.CSSProperties}>{w}</span>{" "}
                </React.Fragment>
              ))}
            </em>
          </p>
        </div>
      </section>

      <div className="flex min-h-0 flex-col lg:overflow-y-auto">
        <header className="flex items-center justify-end px-2 py-2 sm:px-5 sm:py-4">
          <Link href={other.href} className="hover:bg-foreground hover:text-background group inline-flex min-h-11 items-center gap-1.5 rounded-full border border-foreground/20 px-4 text-sm font-medium transition-colors">
            {other.label}
            <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-0.5" aria-hidden />
          </Link>
        </header>
        <div className="flex flex-1 items-start justify-center px-2 pt-6 pb-12 sm:items-center sm:px-5 sm:pt-0">
          <div className="w-full max-w-sm">
            {deleted && (
              <p role="status" className="bg-secondary mb-5 rounded-md p-3 text-sm" data-testid="account-deleted">
                Your account and everything about it has been deleted. You have been signed out everywhere.
              </p>
            )}
            <SignInForm next={next} googleEnabled={providers.google} initialError={error} heading={intent.heading} help={intent.help} />
            {session.state === "unavailable" && (
              <p role="status" className="text-muted-foreground mt-2 text-xs">
                We are having trouble reaching the server. Sign-in may not work right now.
              </p>
            )}
          </div>
        </div>
        <footer className="text-muted-foreground flex justify-center gap-5 px-4 pb-4 text-sm sm:px-8">
          {[
            ["/terms", "Terms"],
            ["/privacy", "Privacy"],
            ["/questions", "Questions"],
          ].map(([href, label]) => (
            <Link key={href} href={href!} className="hover:text-foreground rounded-sm underline-offset-4 hover:underline">
              {label}
            </Link>
          ))}
        </footer>
      </div>
    </main>
  );
}

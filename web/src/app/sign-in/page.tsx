import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import * as React from "react";
import { redirect } from "next/navigation";

import { SignInForm } from "@/components/auth/sign-in-form";
import { Brand } from "@/components/shell/brand";
import { getProviders, getSession } from "@/lib/api/server";
import { productTagline } from "@/lib/config";
import { safeNext } from "@/lib/paths";

export const metadata: Metadata = { title: "Sign in" };

const CODE = "We will email you a six-digit code. No password needed.";

/** One page signs people in and creates accounts; the words fit who is arriving. `italic`: how many closing words of the line are set in italic. */
const INTENTS = {
  seeker: { line: "Only the jobs worth your morning.", italic: 2, heading: "Create your account", help: `${CODE} Already have an account? The same code signs you in.` },
  company: { line: "A short list, with the reasons.", italic: 2, heading: "Ask for access", help: `Use your work email. ${CODE} We review each request before roles can be added.` },
  back: { line: productTagline, italic: 3, heading: "Sign in", help: `${CODE} New here? The same code creates your account.` },
};

const FACTS = [
  { term: "No password", text: "A six-digit code by email, valid for 10 minutes." },
  { term: "Free for job seekers", text: "Companies pay only on a hire." },
  { term: "Your details stay yours", text: "Name, email and phone are shared only when you accept an introduction." },
];

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const params = await searchParams;
  const next = safeNext(params.next);
  const [session, providers] = await Promise.all([getSession(), getProviders()]);
  if (session.state === "signed-in") redirect(next);
  const error = typeof params.error === "string" ? params.error : undefined;
  const deleted = params.deleted === "1";
  // Who is arriving decides the words: a new job seeker, a company, or someone coming back.
  const intent = next.startsWith("/resume") ? INTENTS.seeker : next.startsWith("/company") ? INTENTS.company : INTENTS.back;
  const words = intent.line.split(" ");
  const lead = words.slice(0, -intent.italic);
  const tail = words.slice(-intent.italic);

  return (
    <main className="light-only grid min-h-dvh lg:grid-cols-2">
      {/* The black half: what the product is, in the display serif, over the mark drawn large. */}
      <aside className="bg-ink text-ink-foreground relative isolate hidden flex-col justify-between overflow-clip p-12 lg:flex xl:p-16">
        {/* The two circles of the mark, as large as the panel, sliding in to meet. */}
        <svg aria-hidden viewBox="0 0 800 600" className="text-ink-foreground absolute top-1/2 -right-56 -z-10 w-[56rem] -translate-y-1/2" fill="none">
          <circle className="meet-l" cx="300" cy="300" r="230" stroke="currentColor" strokeOpacity="0.16" strokeWidth="1.5" />
          <circle className="meet-r" cx="500" cy="300" r="230" stroke="currentColor" strokeOpacity="0.16" strokeWidth="1.5" fill="currentColor" fillOpacity="0.04" />
        </svg>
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
        <dl className="note-rise grid grid-cols-3 gap-x-8">
          {FACTS.map((f) => (
            <div key={f.term} className="border-ink-foreground/25 flex flex-col gap-1.5 border-t pt-4">
              <dt className="font-medium">{f.term}</dt>
              <dd className="text-ink-muted text-sm leading-relaxed">{f.text}</dd>
            </div>
          ))}
        </dl>
      </aside>

      <div className="flex min-h-dvh flex-col">
        <header className="flex items-center justify-between px-4 py-5 sm:px-8">
          <div className="lg:invisible">
            <Brand />
          </div>
          <Link href="/home" className="text-muted-foreground hover:text-foreground group inline-flex min-h-11 items-center gap-1.5 rounded-sm text-sm font-medium transition-colors">
            <ArrowLeft className="size-4 transition-transform duration-200 group-hover:-translate-x-0.5" aria-hidden />
            Home
          </Link>
        </header>
        <div className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:items-center sm:pt-0">
          <div className="note-rise w-full max-w-sm">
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
        <footer className="text-muted-foreground flex justify-center gap-5 px-4 pb-6 text-sm sm:px-8">
          <Link href="/terms" className="hover:text-foreground rounded-sm underline-offset-4 hover:underline">
            Terms
          </Link>
          <Link href="/privacy" className="hover:text-foreground rounded-sm underline-offset-4 hover:underline">
            Privacy
          </Link>
          <Link href="/questions" className="hover:text-foreground rounded-sm underline-offset-4 hover:underline">
            Questions
          </Link>
        </footer>
      </div>
    </main>
  );
}

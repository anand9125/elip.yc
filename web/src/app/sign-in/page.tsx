import type { Metadata } from "next";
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

  return (
    <main className="flex min-h-dvh flex-col">
      <header className="px-4 py-5 sm:px-8">
        <Brand />
      </header>
      <div className="flex flex-1 items-start justify-center px-4 pt-6 pb-16 sm:items-center sm:pt-0">
        <div className="bg-card w-full max-w-sm rounded-xl border p-6 shadow-sm sm:p-8">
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
      <footer className="text-muted-foreground px-4 pb-6 text-center text-xs sm:px-8">
        {productTagline}
      </footer>
    </main>
  );
}

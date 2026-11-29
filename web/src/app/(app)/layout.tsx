import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { AppShell } from "@/components/shell/app-shell";
import { ApiUnavailable } from "@/components/shell/api-unavailable";
import { signInUrl } from "@/lib/api/client";
import { getCompanyMe, getSession } from "@/lib/api/server";

// Every signed-in page depends on the session cookie.
export const dynamic = "force-dynamic";

export default async function SignedInLayout({ children }: LayoutProps<"/">) {
  const [session, company] = await Promise.all([getSession(), getCompanyMe()]);
  if (session.state === "signed-out") {
    // The cookie was there (the proxy checked) but the API no longer accepts it.
    const path = (await headers()).get("x-pathname") ?? "/";
    // At "/" a dead cookie should not hide the home page behind sign-in.
    if (path === "/") redirect("/home");
    redirect(signInUrl(path));
  }
  if (session.state === "unavailable") return <ApiUnavailable message={session.message} />;
  return <AppShell user={session.session.user} company={company}>{children}</AppShell>;
}

import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { Onboarding } from "@/components/resume/onboarding";
import { ApiUnavailable } from "@/components/shell/api-unavailable";
import { signInUrl } from "@/lib/api/client";
import { getSession, serverApi } from "@/lib/api/server";

export const metadata: Metadata = { title: "Welcome" };
export const dynamic = "force-dynamic";

/**
 * The first run for a job seeker: add a resume and check what was read,
 * outside the app's frame. Someone who already has a profile goes to Chat.
 */
export default async function WelcomePage() {
  const session = await getSession();
  if (session.state === "signed-out") redirect(signInUrl("/welcome"));
  if (session.state === "unavailable") return <ApiUnavailable message={session.message} />;
  let hasProfile = false;
  try {
    const api = await serverApi();
    const { response } = await api.GET("/api/people/profile", {
      params: { query: { optional: true } },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    hasProfile = response.status === 200;
  } catch {
    // The API is slow or down: show the setup; it reports its own errors.
  }
  if (hasProfile) redirect("/chat");
  return <Onboarding />;
}

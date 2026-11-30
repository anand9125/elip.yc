import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { HiringSetup } from "@/components/company/hiring-setup";
import { ApiUnavailable } from "@/components/shell/api-unavailable";
import { accessStage } from "@/lib/api/companies";
import { signInUrl } from "@/lib/api/client";
import { getCompanyMe, getSession } from "@/lib/api/server";

export const metadata: Metadata = { title: "Set up hiring" };
export const dynamic = "force-dynamic";

/**
 * The guided setup for the hiring side, outside the app's frame: the company
 * (for someone with no organization yet), then a role, one question at a time.
 * A request that is waiting, was refused or is closed has nothing to set up:
 * /company explains where it stands.
 */
export default async function HirePage() {
  const session = await getSession();
  if (session.state === "signed-out") redirect(signInUrl("/hire"));
  if (session.state === "unavailable") return <ApiUnavailable message={session.message} />;
  const me = await getCompanyMe();
  const stage = accessStage(me);
  // Waiting, refused or closed; or no organization while a person reviews each request.
  if (stage !== "approved" && !(stage === "none" && me?.instant_access)) redirect("/company");
  return <HiringSetup organization={stage === "approved" ? (me?.organization?.name ?? null) : null} email={session.session.user.email ?? ""} />;
}

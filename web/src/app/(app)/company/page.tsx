import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { AccessScreen } from "@/components/company/access";
import { PageBody, PageHeader } from "@/components/shell/page";
import { RetryButton } from "@/components/shell/retry-button";
import { isApproved } from "@/lib/api/companies";
import { getCompanyMe } from "@/lib/api/server";

export const metadata: Metadata = { title: "Hiring" };

/** The company side's door: the request form, the waiting states, or straight into Roles. */
export default async function CompanyPage() {
  const me = await getCompanyMe();
  if (me && isApproved(me)) redirect("/company/roles");
  return (
    <>
      <PageHeader title="Hiring" description="Find people who fit a role, with the reason for each, and ask to be introduced." />
      <PageBody className="max-w-2xl">
        {me ? (
          <AccessScreen me={me} />
        ) : (
          <div role="alert" className="flex flex-col items-start gap-3 text-sm">
            <p>We could not load your company access just now.</p>
            <RetryButton />
          </div>
        )}
      </PageBody>
    </>
  );
}

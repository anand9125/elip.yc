import type { Metadata } from "next";

import { CompanyProfile } from "@/components/company/team";
import { PageBody, PageHeader } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Company" };

export default async function CompanyProfilePage() {
  const me = await requireApprovedOrg();
  return (
    <>
      <PageHeader title="Company" description="Your organization's profile." />
      <PageBody className="max-w-2xl">
        <CompanyProfile org={me.organization} myRole={me.membership.role} />
      </PageBody>
    </>
  );
}

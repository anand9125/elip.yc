import type { Metadata } from "next";

import { CompanyProfile } from "@/components/company/team";
import { PageBody, PageHeader, WithAside } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Company profile" };

export default async function CompanyProfilePage() {
  const me = await requireApprovedOrg();
  return (
    <>
      <PageHeader title="Company profile" description="How your company appears to the people you want to meet." />
      <PageBody>
        <WithAside
          aside={
            <>
              <h2 className="text-foreground text-sm font-semibold">Where people see this</h2>
              <p>Your public job pages show the name and the description, under &ldquo;About the company&rdquo;.</p>
              <p>Introduction requests name your company, so the person knows who is asking.</p>
              <p>The website domain decides whose invitations you can send. To change it, reply to any email from us.</p>
            </>
          }
        >
          <CompanyProfile org={me.organization} myRole={me.membership.role} />
        </WithAside>
      </PageBody>
    </>
  );
}

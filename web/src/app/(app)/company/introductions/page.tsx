import type { Metadata } from "next";

import { CompanyIntroductions } from "@/components/company/company-intros";
import { PageBody, PageHeader } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Introductions" };

export default async function CompanyIntroductionsPage() {
  await requireApprovedOrg();
  return (
    <>
      <PageHeader
        width="wide"
        title="Introductions"
        description="Everyone you asked to meet, by role. When someone says yes, their name and contact details appear here."
      />
      <PageBody width="wide">
        <CompanyIntroductions />
      </PageBody>
    </>
  );
}

import type { Metadata } from "next";

import { HiresScreen } from "@/components/company/hires";
import { PageBody, PageHeader } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Hires and fees" };

export default async function HiresPage({ searchParams }: PageProps<"/company/hires">) {
  await requireApprovedOrg();
  const sp = await searchParams;
  const intro = typeof sp.introduction === "string" ? sp.introduction : null;
  return (
    <>
      <PageHeader
        width="wide"
        title="Hires and fees"
        description="Report a hire, see the fee before you confirm, download invoices, and ask for a refund or a prior-contact waiver."
      />
      <PageBody width="wide">
        <HiresScreen initialIntroduction={intro} />
      </PageBody>
    </>
  );
}

import type { Metadata } from "next";

import { RolesList } from "@/components/company/roles-list";
import { PageBody, PageHeader } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Roles" };

export default async function RolesPage() {
  await requireApprovedOrg();
  return (
    <>
      <PageHeader title="Roles" description="Each role you publish gets a shortlist of people who fit, with the reason for each." />
      <PageBody className="max-w-3xl">
        <RolesList />
      </PageBody>
    </>
  );
}

import type { Metadata } from "next";

import { PageBody, PageHeader } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

import { NewRole } from "./new-role-page";

export const metadata: Metadata = { title: "New role" };

export default async function NewRolePage() {
  await requireApprovedOrg();
  return (
    <>
      <PageHeader title="New role" />
      <PageBody className="max-w-3xl">
        <NewRole />
      </PageBody>
    </>
  );
}

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminConsole } from "@/components/admin/admin-console";
import { PageBody, PageHeader } from "@/components/shell/page";
import { getSession } from "@/lib/api/server";

export const metadata: Metadata = { title: "Admin" };

/** For the admin role only; everyone else gets a plain 404. */
export default async function AdminPage() {
  const session = await getSession();
  if (session.state !== "signed-in" || session.session.user.role !== "admin") notFound();
  return (
    <>
      <PageHeader width="wide" title="Admin" description="Company access, hires and fees, spend and job ingestion. Every action asks first and is recorded." />
      <PageBody width="wide">
        <AdminConsole />
      </PageBody>
    </>
  );
}

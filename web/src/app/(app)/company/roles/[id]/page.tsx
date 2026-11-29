import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { RoleDetail } from "@/components/company/role-detail";
import { PageBody } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Role" };

export default async function RolePage({ params }: PageProps<"/company/roles/[id]">) {
  await requireApprovedOrg();
  const { id } = await params;
  return (
    <PageBody width="wide" className="gap-4">
      <Link href="/company/roles" className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm">
        <ChevronLeft className="size-4" aria-hidden /> All roles
      </Link>
      <RoleDetail roleId={id} />
    </PageBody>
  );
}

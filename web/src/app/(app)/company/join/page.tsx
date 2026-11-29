import type { Metadata } from "next";

import { JoinInvitation } from "@/components/company/access";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Join your team" };

export default async function JoinPage({ searchParams }: PageProps<"/company/join">) {
  const { token } = await searchParams;
  const value = Array.isArray(token) ? token[0] : token;
  return (
    <>
      <PageHeader width="focus" title="Invitation" />
      <PageBody width="focus">
        <JoinInvitation token={value ?? null} />
      </PageBody>
    </>
  );
}

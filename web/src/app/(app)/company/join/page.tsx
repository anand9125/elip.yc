import type { Metadata } from "next";

import { JoinInvitation } from "@/components/company/access";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Join your team" };

export default async function JoinPage({ searchParams }: PageProps<"/company/join">) {
  const { token } = await searchParams;
  const value = Array.isArray(token) ? token[0] : token;
  return (
    <>
      <PageHeader title="Invitation" />
      <PageBody className="max-w-2xl">
        <JoinInvitation token={value ?? null} />
      </PageBody>
    </>
  );
}

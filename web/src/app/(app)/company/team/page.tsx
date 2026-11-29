import type { Metadata } from "next";

import { Team } from "@/components/company/team";
import { PageBody, PageHeader } from "@/components/shell/page";
import { getSession } from "@/lib/api/server";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Team" };

export default async function TeamPage() {
  const [me, session] = await Promise.all([requireApprovedOrg(), getSession()]);
  const myId = session.state === "signed-in" ? session.session.user.id : "";
  return (
    <>
      <PageHeader width="wide" title="Team" description={`The people from ${me.organization.name} who can use the company side.`} />
      <PageBody width="wide">
        <Team
          organizationId={me.organization.id}
          myId={myId}
          myRole={me.membership.role}
          domain={me.organization.domain}
        />
      </PageBody>
    </>
  );
}

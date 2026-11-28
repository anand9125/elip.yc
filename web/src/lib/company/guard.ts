import { redirect } from "next/navigation";

import { isApproved, type CompanyMe } from "@/lib/api/companies";
import { getCompanyMe } from "@/lib/api/server";

export type ApprovedMe = CompanyMe & {
  membership: NonNullable<CompanyMe["membership"]>;
  organization: NonNullable<CompanyMe["organization"]>;
};

/** For the pages inside the company area: anyone not in an approved organization goes to /company, which explains. */
export async function requireApprovedOrg(): Promise<ApprovedMe> {
  const me = await getCompanyMe();
  if (!me || !isApproved(me) || !me.membership || !me.organization) redirect("/company");
  return me as ApprovedMe;
}

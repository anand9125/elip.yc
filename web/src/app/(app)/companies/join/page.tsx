import { redirect } from "next/navigation";

/** The invitation email's link (P3-S1 writes `/companies/join?token=`): the join page. */
export default async function CompaniesJoin({ searchParams }: PageProps<"/companies/join">) {
  const { token } = await searchParams;
  const value = Array.isArray(token) ? token[0] : token;
  redirect(value ? `/company/join?token=${encodeURIComponent(value)}` : "/company/join");
}

import type { Metadata } from "next";

import { MyApplications } from "@/components/applications/apply";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Applications" };

export default function ApplicationsPage() {
  return (
    <>
      <PageHeader
        title="Applications"
        description="Jobs you applied to here, what each company has done with your application, and the ones you can still withdraw."
      />
      <PageBody className="max-w-3xl">
        <MyApplications />
      </PageBody>
    </>
  );
}

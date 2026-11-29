import type { Metadata } from "next";

import Link from "next/link";

import { NextSteps, PageBody, PageHeader, WithAside } from "@/components/shell/page";
import { requireApprovedOrg } from "@/lib/company/guard";

import { NewRole } from "./new-role-page";

export const metadata: Metadata = { title: "New role" };

export default async function NewRolePage() {
  await requireApprovedOrg();
  return (
    <>
      <PageHeader title="New role" description="Tell us who you are looking for. Nothing is shown to anyone until you publish." />
      <PageBody>
        <WithAside
          aside={
            <>
              <NextSteps
                steps={[
                  "We pick out the title, level, location, pay and skills.",
                  "You check every field and change what is wrong.",
                  "You publish. A shortlist of people who fit, each with the reason, is ready in about a minute.",
                  "You ask to be introduced. People say yes or no; you see their name only after a yes.",
                ]}
              />
              <p>
                Rather talk it through?{" "}
                <Link href="/company/chat/new" className="text-primary underline underline-offset-4">
                  Describe it in Chat
                </Link>
                .
              </p>
            </>
          }
        >
          <NewRole />
        </WithAside>
      </PageBody>
    </>
  );
}

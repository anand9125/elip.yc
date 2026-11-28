import type { Metadata } from "next";

import { ResumeFlow } from "@/components/resume/resume-flow";
import { PageBody, PageHeader } from "@/components/shell/page";
import { TailoredList } from "@/components/tailoring/tailored-list";

export const metadata: Metadata = { title: "Resume" };

export default function ResumePage() {
  return (
    <>
      <PageHeader title="Resume" description="Your background, as your recruiter reads it." />
      <PageBody className="max-w-5xl">
        <ResumeFlow />
        <div className="mt-10">
          <TailoredList />
        </div>
      </PageBody>
    </>
  );
}

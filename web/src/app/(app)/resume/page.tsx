import type { Metadata } from "next";

import { ResumeFlow } from "@/components/resume/resume-flow";
import { PageBody, PageHeader } from "@/components/shell/page";
import { TailoredList } from "@/components/tailoring/tailored-list";

export const metadata: Metadata = { title: "Resume" };

export default function ResumePage() {
  return (
    <>
      <PageHeader title="Resume" description="Your resume, the copies tailored from it, and what your recruiter read." />
      <PageBody>
        <ResumeFlow shelf={<TailoredList />} />
      </PageBody>
    </>
  );
}

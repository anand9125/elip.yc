import { FileText } from "lucide-react";
import type { Metadata } from "next";

import { EmptyState, PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Resume" };

export default function ResumePage() {
  return (
    <>
      <PageHeader title="Resume" description="Your background, as your recruiter reads it." />
      <PageBody>
        <EmptyState
          icon={FileText}
          title="No resume yet"
          note="Resume upload is not open yet. It arrives in the next release."
        >
          <p>
            Your resume goes here as a PDF or Word file. We read it into a profile you can check
            and correct: roles, skills, education and where you want to work.
          </p>
          <p>Everything else starts from it: your matches and your chat.</p>
        </EmptyState>
      </PageBody>
    </>
  );
}

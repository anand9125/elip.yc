import type { Metadata } from "next";

import { CandidateIntroductions } from "@/components/introductions/candidate-intros";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Introductions" };

export default function IntroductionsPage() {
  return (
    <>
      <PageHeader
        title="Introductions"
        description="Companies hiring through us who would like to meet you. They see your name and contact details only if you say yes."
      />
      <PageBody className="max-w-3xl">
        <CandidateIntroductions />
      </PageBody>
    </>
  );
}

import type { Metadata } from "next";

import { PageBody } from "@/components/shell/page";
import { TailoringReview } from "@/components/tailoring/review";

export const metadata: Metadata = { title: "Tailored resume" };

export default async function TailoredResumePage({ params }: PageProps<"/resume/tailored/[id]">) {
  const { id } = await params;
  return (
    <PageBody className="max-w-5xl">
      <TailoringReview id={id} />
    </PageBody>
  );
}

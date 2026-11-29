import { ChevronLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ApplyPanel } from "@/components/applications/apply";
import { PageBody, PageHeader } from "@/components/shell/page";
import { getPublicJob } from "@/lib/api/public-jobs";

export const metadata: Metadata = { title: "Apply" };

/** Signed in (the proxy sends a signed-out visitor to sign-in and back here). */
export default async function ApplyPage({ params }: PageProps<"/jobs/[slug]/apply">) {
  const { slug } = await params;
  const got = await getPublicJob(slug);
  if (got.state === "missing") notFound();
  return (
    <>
      <PageHeader
        width="focus"
        title={got.state === "open" ? `Apply: ${got.job.title}` : "Apply"}
        description={got.state === "open" ? got.job.company.name : undefined}
      />
      <PageBody width="focus" className="gap-4">
        <Link href={`/jobs/${slug}`} className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm">
          <ChevronLeft className="size-4" aria-hidden /> Back to the job
        </Link>
        {got.state === "open" ? (
          <ApplyPanel jobId={got.job.job_id} />
        ) : (
          <p className="text-sm" data-testid="job-closed">
            {got.state === "closed" ? "This job is no longer taking applications." : "This job could not be loaded. Try again in a minute."}
          </p>
        )}
      </PageBody>
    </>
  );
}

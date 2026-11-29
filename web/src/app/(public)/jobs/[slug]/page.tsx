import { Briefcase, MapPin, Wallet } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Brand } from "@/components/shell/brand";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { getPublicJob, jsonLdScript, salaryLine } from "@/lib/api/public-jobs";
import { productName } from "@/lib/config";
import { label } from "@/lib/vocab";

export async function generateMetadata({ params }: PageProps<"/jobs/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const got = await getPublicJob(slug);
  if (got.state !== "open") return { title: got.state === "closed" ? "Job closed" : "Job not found", robots: { index: false } };
  const { job } = got;
  return {
    title: `${job.title} at ${job.company.name}`,
    description: (job.summary ?? job.description).slice(0, 160),
    alternates: { canonical: job.url },
    openGraph: { title: `${job.title} at ${job.company.name}`, description: (job.summary ?? "").slice(0, 160), url: job.url },
  };
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex h-14 items-center border-b px-4 sm:px-8">
        <Brand />
      </header>
      <main id="main" className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-6 sm:py-10">
        {children}
      </main>
    </div>
  );
}

/** A job a company hosts here, readable by anyone. Applying goes through sign-in and back. */
export default async function PublicJobPage({ params }: PageProps<"/jobs/[slug]">) {
  const { slug } = await params;
  const got = await getPublicJob(slug);
  if (got.state === "missing") notFound();
  if (got.state === "closed" || got.state === "error")
    return (
      <Shell>
        <section className="flex flex-col gap-3 py-10 text-center" data-testid={got.state === "closed" ? "job-closed" : "job-error"}>
          <h1 className="text-xl font-semibold">
            {got.state === "closed" ? "This job is no longer taking applications" : "This job page could not be loaded"}
          </h1>
          <p className="text-muted-foreground text-sm">
            {got.state === "closed"
              ? "The company has paused or closed the role. If you applied, your application stays where it is."
              : "Try again in a minute."}
          </p>
          <Link href="/matches" className="text-primary text-sm underline underline-offset-4">
            See jobs picked for you
          </Link>
        </section>
      </Shell>
    );

  const { job } = got;
  const pay = salaryLine(job.salary);
  const facts = [
    job.seniority ? label(job.seniority) : null,
    job.employment_type ? label(job.employment_type) : null,
    job.work_mode ? label(job.work_mode) : null,
  ].filter(Boolean);
  const applyHref = `/jobs/${job.slug}/apply`;
  return (
    <Shell>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLdScript(job.json_ld) }} />
      <article className="flex flex-col gap-6" data-testid="public-job">
        <header className="flex flex-col gap-3">
          <p className="text-muted-foreground text-sm">{job.company.name}</p>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{job.title}</h1>
          <div className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {job.locations.length > 0 && (
              <span className="flex items-center gap-1">
                <MapPin className="size-4" aria-hidden /> {job.locations.join(" · ")}
              </span>
            )}
            {facts.length > 0 && (
              <span className="flex items-center gap-1">
                <Briefcase className="size-4" aria-hidden /> {facts.join(" · ")}
              </span>
            )}
            {pay && (
              <span className="flex items-center gap-1">
                <Wallet className="size-4" aria-hidden /> {pay}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Link href={applyHref} className={buttonVariants()} data-testid="public-apply">
              Apply
            </Link>
            <span className="text-muted-foreground text-xs">You sign in first, then choose the resume to send.</span>
          </div>
        </header>
        {job.summary && <p className="text-base">{job.summary}</p>}
        {job.skills.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Skills">
            {job.skills.map((s) => (
              <li key={s}>
                <Badge variant="outline">{s}</Badge>
              </li>
            ))}
          </ul>
        )}
        <section className="flex flex-col gap-2">
          <h2 className="font-semibold">About the role</h2>
          <p className="text-sm leading-relaxed whitespace-pre-wrap">{job.description}</p>
        </section>
        {job.company.description && (
          <section className="flex flex-col gap-2">
            <h2 className="font-semibold">About {job.company.name}</h2>
            <p className="text-sm leading-relaxed whitespace-pre-wrap">{job.company.description}</p>
            {job.company.website && /^https?:\/\//.test(job.company.website) && (
              <a href={job.company.website} rel="noreferrer noopener" className="text-primary w-fit text-sm underline underline-offset-4">
                {job.company.website.replace(/^https?:\/\//, "")}
              </a>
            )}
          </section>
        )}
        <footer className="border-t pt-4">
          <Link href={applyHref} className={buttonVariants({ variant: "outline" })}>
            Apply to {job.company.name}
          </Link>
          <p className="text-muted-foreground mt-3 text-xs">
            {job.company.name} is hiring through {productName}. Your resume and contact details go to them only when you apply.
          </p>
        </footer>
      </article>
    </Shell>
  );
}

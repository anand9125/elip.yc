import type { Metadata } from "next";

import { PageBody, PageHeader } from "@/components/shell/page";
import { SessionControls, ThemeChoice } from "@/components/settings/controls";
import { getSession } from "@/lib/api/server";

export const metadata: Metadata = { title: "Settings" };

function Section({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-4 border-b py-6 first:pt-0 last:border-b-0 md:grid-cols-[14rem_1fr] md:gap-8">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        <p className="text-muted-foreground text-sm">{description}</p>
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export default async function SettingsPage() {
  const session = await getSession();
  const user = session.state === "signed-in" ? session.session.user : undefined;

  return (
    <>
      <PageHeader title="Settings" description="Your account, how the app looks, and where you are signed in." />
      <PageBody className="max-w-4xl">
        <Section title="Account" description="How you sign in.">
          <dl className="grid gap-3 text-sm sm:grid-cols-[8rem_1fr]">
            <dt className="text-muted-foreground">Email</dt>
            <dd className="break-all">{user?.email}</dd>
            <dt className="text-muted-foreground">Name</dt>
            <dd>{user?.name || <span className="text-muted-foreground">Not set yet. It comes from your resume.</span>}</dd>
          </dl>
        </Section>
        <Section title="Appearance" description="Light, dark, or the same as your device.">
          <ThemeChoice />
        </Section>
        <Section title="Job preferences" description="What you want and what you will not take.">
          <p className="text-muted-foreground text-sm">
            Nothing here yet. Your preferences will be listed here as you tell your recruiter about
            them in chat, and you will be able to change or remove each one.
          </p>
        </Section>
        <Section title="Sessions" description="Sign out here or on every device.">
          <SessionControls />
        </Section>
      </PageBody>
    </>
  );
}

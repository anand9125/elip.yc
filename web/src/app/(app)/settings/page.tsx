import type { Metadata } from "next";

import { SettingsPreferences } from "@/components/preferences/settings-preferences";
import { PageBody, PageHeader } from "@/components/shell/page";
import {
  BlocksSection,
  DataSection,
  DigestSection,
  VisibilitySection,
} from "@/components/settings/account-sections";
import { SessionControls, ThemeChoice } from "@/components/settings/controls";
import { getSession } from "@/lib/api/server";

export const metadata: Metadata = { title: "Settings" };

function Section({
  id,
  title,
  description,
  children,
}: {
  id: string;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} data-testid={`section-${id}`} className="grid gap-4 border-b py-6 first:pt-0 last:border-b-0 md:grid-cols-[14rem_1fr] md:gap-8">
      <div>
        <h2 id={`${id}-title`} className="text-base font-semibold">
          {title}
        </h2>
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
      <PageHeader title="Settings" description="Your account, the morning email, who can see you, and your data." />
      <PageBody className="max-w-4xl">
        <Section id="account" title="Account" description="How you sign in.">
          <dl className="grid gap-3 text-sm sm:grid-cols-[8rem_1fr]">
            <dt className="text-muted-foreground">Email</dt>
            <dd className="break-all">{user?.email}</dd>
            <dt className="text-muted-foreground">Name</dt>
            <dd>{user?.name || <span className="text-muted-foreground">Not set yet. It comes from your resume.</span>}</dd>
          </dl>
        </Section>
        <Section id="digest" title="Morning email" description="Your new matches, once a day, at the hour you pick.">
          <DigestSection />
        </Section>
        <Section id="visibility" title="Profile visibility" description="Whether companies can find you.">
          <VisibilitySection />
        </Section>
        <Section
          id="blocks"
          title="Blocked companies"
          description="These companies never see your profile, even when it is visible."
        >
          <BlocksSection />
        </Section>
        <Section id="preferences" title="Job preferences" description="What you want, and what you will not take.">
          <SettingsPreferences />
        </Section>
        <Section id="appearance" title="Appearance" description="Light, dark, or the same as your device.">
          <ThemeChoice />
        </Section>
        <Section id="sessions" title="Sessions" description="Sign out here or on every device.">
          <SessionControls />
        </Section>
        <Section id="data" title="Your data" description="Take a copy, or delete it all.">
          {user && <DataSection email={user.email} />}
        </Section>
      </PageBody>
    </>
  );
}

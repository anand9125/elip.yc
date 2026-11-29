"use client";

import Link from "next/link";
import * as React from "react";

import { PreferencesEditor } from "@/components/preferences/preferences-editor";
import { myProfile } from "@/lib/api/people";

/** The preferences editor in Settings, once there is a profile to attach them to. */
export function SettingsPreferences() {
  const [profileId, setProfileId] = React.useState<string | null | undefined>(undefined);
  React.useEffect(() => {
    void myProfile().then(({ profile }) => setProfileId(profile?.id ?? null));
  }, []);
  if (profileId === undefined) return <p className="text-muted-foreground text-sm">Loading…</p>;
  if (profileId === null)
    return (
      <p className="text-muted-foreground text-sm">
        Add your{" "}
        <Link href="/resume" className="text-primary underline underline-offset-4">
          resume
        </Link>{" "}
        first. Your preferences belong to your profile.
      </p>
    );
  return <PreferencesEditor profileId={profileId} />;
}

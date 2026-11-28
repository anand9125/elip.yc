"use client";

import Link from "next/link";
import * as React from "react";

import { PreferencesEditor } from "@/components/preferences/preferences-editor";
import { browserApi } from "@/lib/api/client";

/** The preferences editor in Settings, once there is a profile to attach them to. */
export function SettingsPreferences() {
  const [profileId, setProfileId] = React.useState<string | null | undefined>(undefined);
  React.useEffect(() => {
    void browserApi()
      .GET("/api/people/profile")
      .then(({ data }) => setProfileId(data?.id ?? null));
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

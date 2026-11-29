"use client";

import { useState } from "react";

import { onboardingVideoUrl } from "@/lib/config";

import { PostingStream } from "./posting-stream";

/**
 * The picture beside the sign-in form: the onboarding film, silent and
 * looping. It is served from the URL in config, not from this repository.
 * If it cannot be loaded, the drawn version of the same idea takes its place.
 */
export function OnboardingVideo() {
  const [failed, setFailed] = useState(false);
  if (failed || !onboardingVideoUrl) return <PostingStream />;
  return (
    <video
      className="absolute inset-0 size-full object-cover"
      src={onboardingVideoUrl}
      autoPlay
      muted
      loop
      playsInline
      preload="auto"
      aria-hidden
      tabIndex={-1}
      onError={() => setFailed(true)}
    />
  );
}

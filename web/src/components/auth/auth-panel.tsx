import * as React from "react";

import { Brand } from "@/components/shell/brand";

import { OnboardingVideo } from "./onboarding-video";
import { Tilt } from "./tilt";

/**
 * The picture half of sign-in and of the first-run setup: the onboarding
 * film in a rounded panel that opens like a shutter, the mark over its
 * corner, and one line in the display serif underneath. `italic` is how many
 * closing words of the line are set in italic.
 */
export function AuthPanel({ line, italic, className = "" }: { line: string; italic: number; className?: string }) {
  const words = line.split(" ");
  const lead = words.slice(0, -italic);
  const tail = words.slice(-italic);
  const word = (w: string, i: number) => (
    <React.Fragment key={i}>
      <span style={{ "--i": i + 4 } as React.CSSProperties}>{w}</span>{" "}
    </React.Fragment>
  );
  return (
    <section className={`panel-open bg-secondary relative flex min-h-64 flex-col overflow-hidden rounded-3xl [perspective:1400px] lg:min-h-0 ${className}`}>
      <div className="absolute top-0 left-0 z-10 p-5 sm:p-7">
        <Brand href="/home" />
      </div>
      <Tilt className="relative min-h-64 flex-1">
        <OnboardingVideo />
      </Tilt>
      <div className="relative hidden items-end justify-between gap-6 p-7 lg:flex xl:p-9">
        <p className="rise font-display max-w-[16ch] text-4xl leading-[1.02] tracking-[-0.025em] text-balance xl:text-5xl">
          {lead.map(word)}
          <em className="rise">{tail.map((w, i) => word(w, i + lead.length))}</em>
        </p>
      </div>
    </section>
  );
}

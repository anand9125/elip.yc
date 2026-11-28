import Link from "next/link";

import { Brand } from "@/components/shell/brand";
import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col">
      <header className="px-4 py-5 sm:px-8">
        <Brand />
      </header>
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 pb-24 text-center">
        <p className="text-muted-foreground font-mono text-sm">404</p>
        <h1 className="text-xl font-semibold">This page does not exist</h1>
        <p className="text-muted-foreground max-w-sm text-sm">
          The link may be old or mistyped. Your chat, matches and resume are one click away.
        </p>
        <Link href="/" className={buttonVariants({ className: "mt-2" })}>
          Go to the app
        </Link>
      </div>
    </main>
  );
}

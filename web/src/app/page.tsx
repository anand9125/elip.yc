import { HealthCard } from "@/components/health-card";
import { fetchHealth } from "@/lib/health";

// The health check must run on every request, not once at build time.
export const dynamic = "force-dynamic";

export default async function Home() {
  const result = await fetchHealth();

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 p-6">
      <div className="flex max-w-md flex-col gap-2 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Foundation is up</h1>
        <p className="text-muted-foreground text-sm">
          This page calls the API&apos;s health check through the generated client. Product screens
          arrive with the next steps.
        </p>
      </div>
      <HealthCard result={result} />
    </main>
  );
}

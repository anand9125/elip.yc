export default function Loading() {
  return (
    <div role="status" aria-live="polite" className="flex flex-1 flex-col gap-4 px-4 py-6 sm:px-8">
      <span className="sr-only">Loading…</span>
      <div className="bg-muted h-7 w-40 animate-pulse rounded-md" />
      <div className="bg-muted h-4 w-72 max-w-full animate-pulse rounded-md" />
      <div className="bg-muted mt-6 h-40 w-full animate-pulse rounded-lg" />
    </div>
  );
}

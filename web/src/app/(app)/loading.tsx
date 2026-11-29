/** The page frame while a page loads: the same header and body boxes as PageHeader and PageBody, so nothing jumps. */
export default function Loading() {
  return (
    <div role="status" aria-live="polite" className="flex flex-1 flex-col">
      <span className="sr-only">Loading…</span>
      <div className="border-b px-4 py-5 sm:px-8 sm:py-6">
        <div className="flex max-w-5xl flex-col gap-2">
          <div className="bg-muted h-7 w-40 rounded-md motion-safe:animate-pulse sm:h-8" />
          <div className="bg-muted h-4 w-80 max-w-full rounded-md motion-safe:animate-pulse" />
        </div>
      </div>
      <div className="px-4 py-6 sm:px-8 sm:py-8">
        <div className="flex max-w-5xl flex-col gap-3">
          {[0, 1, 2].map((i) => (
            <div key={i} className="bg-card flex flex-col gap-2 rounded-xl border p-4">
              <div className="bg-muted h-4 w-1/3 rounded motion-safe:animate-pulse" />
              <div className="bg-muted h-3 w-2/3 rounded motion-safe:animate-pulse" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

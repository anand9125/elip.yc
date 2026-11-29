import { SiteFooter, SiteHeader } from "@/components/marketing/chrome";

/** The public pages: no sign-in, a plain header and footer, static. */
export default function MarketingLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mono light-only flex min-h-dvh flex-col overflow-x-clip">
      <a href="#main" className="bg-primary text-primary-foreground sr-only rounded-md px-3 py-2 focus:not-sr-only focus:absolute focus:top-2 focus:left-2">
        Skip to content
      </a>
      <SiteHeader />
      <main id="main" className="flex-1">
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}

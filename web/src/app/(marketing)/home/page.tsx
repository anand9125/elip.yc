// Served at "/" for a signed-out visitor: the proxy rewrites "/" here when there is no session cookie.
import { PAGES } from "@/components/marketing/content";
import { HomeView } from "@/components/marketing/home-view";
import { pageMetadata } from "@/components/marketing/page-view";

export const dynamic = "force-static";
export const metadata = pageMetadata(PAGES.home);

export default function Page() {
  return <HomeView />;
}

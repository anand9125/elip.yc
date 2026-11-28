import { PAGES } from "@/components/marketing/content";
import { PageView, pageMetadata } from "@/components/marketing/page-view";

export const dynamic = "force-static";
export const metadata = pageMetadata(PAGES.companies);

export default function Page() {
  return <PageView page={PAGES.companies} />;
}

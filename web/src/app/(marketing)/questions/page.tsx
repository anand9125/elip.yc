import { PAGES } from "@/components/marketing/content";
import { PageView, pageMetadata } from "@/components/marketing/page-view";

export const dynamic = "force-static";
export const metadata = pageMetadata(PAGES.questions);

export default function Page() {
  return <PageView page={PAGES.questions} />;
}

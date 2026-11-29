import type { Metadata } from "next";

import { ChatScreen } from "@/components/chat/chat-screen";
import { requireApprovedOrg } from "@/lib/company/guard";

export const metadata: Metadata = { title: "Hiring chat" };

/** `/company/chat[/new|/<id>]`: the hiring-manager agent, the same screen as the candidate chat. */
export default async function CompanyChatPage({ params }: PageProps<"/company/chat/[[...id]]">) {
  const me = await requireApprovedOrg();
  const { id } = await params;
  const segment = id?.[0];
  const conversationId = segment && segment !== "new" ? segment : null;
  return (
    <ChatScreen
      conversationId={conversationId}
      phoneView={segment ? "conversation" : "list"}
      organizationId={me.organization.id}
    />
  );
}

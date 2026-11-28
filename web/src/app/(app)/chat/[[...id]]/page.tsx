import type { Metadata } from "next";

import { ChatScreen } from "@/components/chat/chat-screen";

export const metadata: Metadata = { title: "Chat" };

/**
 * `/chat`: the conversation list (on a phone; the desktop shows a new
 * conversation beside it). `/chat/new`: a new conversation. `/chat/<id>`: one
 * conversation. One page for all three, so starting a conversation can change
 * the address without leaving the page while the reply streams.
 */
export default async function ChatPage({ params }: PageProps<"/chat/[[...id]]">) {
  const { id } = await params;
  const segment = id?.[0];
  const conversationId = segment && segment !== "new" ? segment : null;
  return <ChatScreen conversationId={conversationId} phoneView={segment ? "conversation" : "list"} />;
}

import type { Metadata } from "next";

import { ChatScreen, FIRST_MESSAGE } from "@/components/chat/chat-screen";

export const metadata: Metadata = { title: "Chat" };

/**
 * `/chat`: the conversation list (on a phone; the desktop shows a new
 * conversation beside it). `/chat/new`: a new conversation. `/chat/<id>`: one
 * conversation. One page for all three, so starting a conversation can change
 * the address without leaving the page while the reply streams.
 */
export default async function ChatPage({ params, searchParams }: PageProps<"/chat/[[...id]]">) {
  const { id } = await params;
  // Straight from the setup: the first message is sent for them.
  const first = (await searchParams).first === "1";
  const segment = id?.[0];
  const conversationId = segment && segment !== "new" ? segment : null;
  return <ChatScreen conversationId={conversationId} phoneView={segment ? "conversation" : "list"} autoStart={first && !conversationId ? FIRST_MESSAGE : undefined} />;
}

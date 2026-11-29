import type { Metadata } from "next";

import { ChatScreen } from "@/components/chat/chat-screen";

export const metadata: Metadata = { title: "Picks" };

/** Picks: the conversation, with every current pick listed beside it. */
export default function PicksPage() {
  return <ChatScreen conversationId={null} phoneView="list" picks />;
}

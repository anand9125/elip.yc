import { MessageSquare } from "lucide-react";
import type { Metadata } from "next";

import { EmptyState, PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Chat" };

export default function ChatPage() {
  return (
    <>
      <PageHeader title="Chat" description="Talk to your recruiter in plain words." />
      <PageBody>
        <EmptyState
          icon={MessageSquare}
          title="No conversations yet"
          action={{ href: "/resume", label: "Add your resume" }}
          note="Chat opens once your resume is in."
        >
          <p>
            This is where you tell your recruiter what you want, ask why a job was picked, and
            change your mind. It remembers what you say.
          </p>
          <p>Start with your resume, so it knows your background before you talk.</p>
        </EmptyState>
      </PageBody>
    </>
  );
}

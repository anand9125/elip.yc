import type { Metadata } from "next";

import { NotificationList } from "@/components/notifications/notification-list";
import { PageBody, PageHeader } from "@/components/shell/page";

export const metadata: Metadata = { title: "Notifications" };

export default function NotificationsPage() {
  return (
    <>
      <PageHeader title="Notifications" description="Your morning matches and other updates." />
      <PageBody className="max-w-3xl">
        <NotificationList />
      </PageBody>
    </>
  );
}

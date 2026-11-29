import type { Metadata } from "next";

import { Tracker } from "@/components/tracker/tracker";

export const metadata: Metadata = { title: "Tracker" };

export default function TrackerPage() {
  return <Tracker />;
}

import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "elip-yc",
  description: "An AI recruiter that works both sides of hiring.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

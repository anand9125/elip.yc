import { ImageResponse } from "next/og";

import { productName } from "@/lib/config";

export const alt = `${productName}: the few jobs a friend would send you`;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

/** The social card for the public pages: the mark, the name, one line. */
export default function Image() {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between", padding: 80, background: "#faf9f6", color: "#25272d" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
          <svg width="72" height="72" viewBox="0 0 32 32">
            <circle cx="12" cy="16" r="8" fill="none" stroke="#1f6a70" strokeWidth="3" />
            <circle cx="20" cy="16" r="8" fill="#1f6a70" fillOpacity="0.35" stroke="#1f6a70" strokeWidth="3" />
          </svg>
          <span style={{ fontSize: 56, fontWeight: 700 }}>{productName}</span>
        </div>
        <div style={{ fontSize: 84, fontWeight: 700, lineHeight: 1.05, maxWidth: 950 }}>Only the jobs worth your morning.</div>
        <div style={{ fontSize: 32, color: "#5d6270" }}>Free for job seekers. Companies pay only on a hire.</div>
      </div>
    ),
    size,
  );
}

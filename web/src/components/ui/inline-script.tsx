"use client";

/**
 * A script that runs from the server-rendered HTML only. On the client React
 * renders it as `text/plain`, so it does not warn about a `<script>` it would
 * never run (Next guide: preventing a flash before hydration).
 */
export function InlineScript({ html, type = "text/javascript" }: { html: string; type?: string }) {
  return (
    <script
      type={typeof window === "undefined" ? type : "text/plain"}
      suppressHydrationWarning
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

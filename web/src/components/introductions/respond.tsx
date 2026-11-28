"use client";

import * as React from "react";

import { ErrorNote, Loading } from "@/components/company/states";
import { IntroRequest } from "@/components/introductions/candidate-intros";
import { browserApi } from "@/lib/api/client";
import { companyError, type RespondPreview } from "@/lib/api/companies";

/**
 * The page the email's links open. It shows the request and asks to confirm;
 * opening it never accepts or declines anything.
 */
export function RespondByLink({ token, action }: { token: string | null; action: "accept" | "decline" | null }) {
  const [preview, setPreview] = React.useState<RespondPreview | null>(null);
  const [error, setError] = React.useState<string | null>(token ? null : "This link is not valid.");

  React.useEffect(() => {
    if (!token) return;
    void browserApi()
      .GET("/api/introductions/respond", { params: { query: { token, action } } })
      .then(({ data, error: e }) => (data ? setPreview(data) : setError(companyError(e, "We could not open this request."))));
  }, [token, action]);

  if (error) return <ErrorNote message={error} />;
  if (!preview) return <Loading label="Opening the request…" />;

  return (
    <IntroRequest
      intro={preview.introduction}
      initial={preview.can_respond ? action : null}
      decide={async (decision, reason) => {
        const { data, error: e } = await browserApi().POST("/api/introductions/respond", {
          body: { token: token as string, decision, reason },
        });
        if (!data) return companyError(e);
        setPreview({ ...preview, introduction: data, can_respond: false });
        return null;
      }}
    />
  );
}

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { IntroRequest } from "@/components/introductions/candidate-intros";
import type { CandidateIntroduction, CompanyIntroduction, ShortlistEntry } from "@/lib/api/companies";

import { ShortlistCard } from "./shortlist";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn(), replace: vi.fn() }) }));

const entry: ShortlistEntry = {
  profile: {
    id: "p1",
    headline: "Senior backend engineer, payments",
    seniority: "senior",
    years_experience: 8,
    location: "Bengaluru, India",
    experiences: [],
    education: [],
    skills: [],
  },
  match_id: "m1",
  label: "strong_fit",
  headline_reason: "Has built payment ledgers",
  reasons: ["Eight years of Python"],
  gaps: ["No Kubernetes"],
  to_check: ["Notice period"],
  appeal: "Owns a new ledger from scratch",
  feedback: null,
  feedback_reason: null,
};

const intro = (status: CompanyIntroduction["status"]): CompanyIntroduction => ({
  id: "i1",
  role_id: "r1",
  profile_id: "p1",
  status,
  requested_at: "2026-11-20T00:00:00Z",
  expires_at: null,
  decided_at: null,
  introduced_at: null,
  note: null,
  profile: entry.profile,
  contact: null,
});

describe("ShortlistCard", () => {
  it("uses the company explanation, with its evidence, never the judge's words (B43)", () => {
    const explained: ShortlistEntry = {
      ...entry,
      headline_reason: "You said: no fintech", // the judge's text must not show
      reasons: ["you would love this"],
      explanation: {
        version: 1,
        headline: "They led a settlement ledger rebuild in Go.",
        reasons: [{ text: "Rebuilt a ledger in Go", evidence: "settlement ledger rebuild in Go" }],
        to_check: [{ text: "Kafka in production", evidence: "run Kafka in production" }],
        appeal: [{ text: "Hybrid in Bengaluru fits what they want", want: "open to hybrid work", source: "code" }],
        wants: ["open to hybrid work"],
        dropped: 0,
        prompt_version: "company_explain.v1",
      },
    };
    render(<ShortlistCard roleId="r1" entry={explained} intro={undefined} canRequest onIntro={() => {}} />);
    expect(screen.getByTestId("card-reason")).toHaveTextContent("They led a settlement ledger rebuild in Go.");
    expect(screen.getByTestId("why-fit")).toHaveTextContent("From their profile: “settlement ledger rebuild in Go”");
    expect(screen.getByTestId("to-check")).toHaveTextContent("From your role: “run Kafka in production”");
    expect(screen.getByTestId("appeal")).toHaveTextContent("Hybrid in Bengaluru fits what they want");
    expect(document.body).not.toHaveTextContent("You said");
    expect(document.body).not.toHaveTextContent("you would love this");
  });

  it("shows the anonymous header, fit label, reasons, checks and appeal", () => {
    render(<ShortlistCard roleId="r1" entry={entry} intro={undefined} canRequest onIntro={() => {}} />);
    expect(screen.getByTestId("card-headline")).toHaveTextContent("Senior backend engineer, payments");
    expect(screen.getByText("Senior · 8 yrs · Bengaluru, India")).toBeInTheDocument();
    expect(screen.getByTestId("fit-label")).toHaveTextContent("Strong fit");
    expect(screen.getByTestId("why-fit")).toHaveTextContent("Eight years of Python");
    expect(screen.getByTestId("to-check")).toHaveTextContent("No Kubernetes");
    expect(screen.getByTestId("to-check")).toHaveTextContent("Notice period");
    expect(screen.getByTestId("appeal")).toHaveTextContent("Owns a new ledger");
    expect(screen.getByTestId("intro-state")).toHaveTextContent("No introduction requested");
  });

  it("says what the person will be told before a request is sent", () => {
    render(<ShortlistCard roleId="r1" entry={entry} intro={undefined} canRequest onIntro={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Ask for an introduction/ }));
    expect(screen.getByTestId("intro-form")).toHaveTextContent("only if they say yes");
  });

  it.each([
    ["requested", "Introduction requested"],
    ["accepted", "Accepted"],
    ["declined", "Declined"],
    ["no_reply", "Expired, no reply"],
  ] as const)("states the introduction state %s on the card, with no request button", (status, text) => {
    render(<ShortlistCard roleId="r1" entry={entry} intro={intro(status)} canRequest={false} onIntro={() => {}} />);
    expect(screen.getByTestId("intro-state")).toHaveTextContent(text);
    expect(screen.queryByRole("button", { name: /Ask for an introduction/ })).toBeNull();
  });

  it("never shows contact details, even for an accepted introduction", () => {
    const accepted = { ...intro("accepted"), contact: { name: "Asha Rao", email: "asha@x.com", phone: "+91 1" } };
    const { container } = render(<ShortlistCard roleId="r1" entry={entry} intro={accepted} canRequest={false} onIntro={() => {}} />);
    expect(container.textContent).not.toMatch(/Asha|asha@x\.com|\+91/);
    expect(screen.getByRole("link", { name: /contact details in Introductions/ })).toHaveAttribute("href", "/company/introductions");
  });
});

const candidateIntro: CandidateIntroduction = {
  id: "i1",
  company: "Acme",
  role_title: "Backend Engineer",
  status: "requested",
  reasons: ["Built payment APIs"],
  appeal: null,
  note: "Loved your ledger work",
  requested_at: "2026-11-20T00:00:00Z",
  expires_at: "2026-12-04T00:00:00Z",
  decided_at: null,
  introduced_at: null,
  decline_reason: null,
  show_again_requested: false,
};

describe("IntroRequest", () => {
  it("does nothing until the person confirms, then accepts", async () => {
    const decide = vi.fn().mockResolvedValue(null);
    render(<IntroRequest intro={candidateIntro} decide={decide} initial="accept" />);
    expect(decide).not.toHaveBeenCalled();
    expect(screen.getByTestId("confirm-accept")).toHaveTextContent("Share your name, email and phone with Acme");
    fireEvent.click(screen.getByRole("button", { name: /Yes, share my details/ }));
    await vi.waitFor(() => expect(decide).toHaveBeenCalledWith("accept", null));
  });

  it("declines with an optional reason and says the company never sees it", async () => {
    const decide = vi.fn().mockResolvedValue(null);
    render(<IntroRequest intro={candidateIntro} decide={decide} />);
    expect(screen.getByText(/never your reason/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /No, thanks/ }));
    fireEvent.change(screen.getByLabelText(/Why not/), { target: { value: "Not now" } });
    fireEvent.click(screen.getByRole("button", { name: "Decline" }));
    await vi.waitFor(() => expect(decide).toHaveBeenCalledWith("decline", "Not now"));
  });

  it("shows the note and why they were picked, and no buttons once answered", () => {
    render(<IntroRequest intro={{ ...candidateIntro, status: "accepted" }} decide={vi.fn()} />);
    expect(screen.getByTestId("intro-note")).toHaveTextContent("Loved your ledger work");
    expect(screen.getByText("Built payment APIs")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByTestId("accepted-note")).toBeInTheDocument();
  });
});

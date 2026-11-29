/**
 * Every word on the public pages, as data. The pages render it as HTML and
 * `/text/<page>` renders the same data as plain text for agents, so the two
 * cannot say different things. Every claim here is listed, with the code
 * that makes it true, in `architect/elip-architec-decision/reports/L5.md`.
 */
import { productName as name } from "@/lib/config";

import { DIGEST_TERMS as D, FEE_TERMS as F, INTRO_TERMS as I } from "./terms";

export type Block =
  | { kind: "p"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "steps"; items: { title: string; text: string }[] }
  | { kind: "qa"; items: { q: string; a: string }[] }
  | { kind: "terms"; rows: { term: string; value: string }[] }
  | { kind: "preview"; which: "match" | "set-aside" | "diff" | "shortlist"; caption: string };

export type Section = { id: string; heading: string; blocks: Block[] };

export type Action = { label: string; href: string };

export type Page = {
  slug: "home" | "companies" | "pricing" | "questions" | "terms" | "privacy";
  path: string;
  title: string;
  description: string;
  eyebrow?: string;
  headline: string;
  lede: string;
  action?: Action;
  secondary?: Action;
  draft?: boolean;
  sections: Section[];
};

/** A calendar day, such as "4 July 2027". Overflowing days roll into the next month. */
const day = (y: number, m: number, d: number) =>
  new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

const p = (text: string): Block => ({ kind: "p", text });
const list = (...items: string[]): Block => ({ kind: "list", items });

export const CANDIDATE_START: Action = { label: "Start with your resume", href: "/sign-in?next=%2Fwelcome" };
export const COMPANY_START: Action = { label: "Ask for access", href: "/sign-in?next=%2Fcompany" };

const home: Page = {
  slug: "home",
  path: "/",
  title: `${name}: the few jobs a friend would send you`,
  description: `${name} reads new roles every day and sends you only the few that fit, each with the reason, what is missing, and what it set aside. Free for job seekers.`,
  eyebrow: "For people looking for work",
  headline: "Only the jobs worth your morning.",
  lede: `Tell ${name} what you want next and what you would never take. Each morning it sends the few roles that fit, says why, and shows you what it left out.`,
  action: CANDIDATE_START,
  secondary: { label: "Hiring? See how it works for companies", href: "/companies" },
  sections: [
    {
      id: "how",
      heading: "How it works",
      blocks: [
        {
          kind: "steps",
          items: [
            { title: "Upload your resume", text: "A PDF or Word file (.docx), up to 5 MB. It becomes a profile you can read and correct." },
            { title: "Talk about what comes next", text: "A conversation about the work you want, where you can work from, and your dealbreakers. It says back what it understood." },
            { title: "New roles each morning", text: `Job boards are read every few hours. At ${D.hour}:00 your time you get up to ${D.maxMatches} matches. Some mornings there are none, and then we send nothing.` },
            { title: "Dealbreakers are respected", text: "A role that crosses one of your rules is set aside, and you can see which rule set it aside." },
            { title: "Each match explained", text: "A label (strong fit, fit or stretch), one line on why, what might be missing, and what to check before you apply." },
            { title: "A tailored resume you approve", text: "Every edit is shown as the old line and the new line. Nothing is used until you approve it." },
          ],
        },
      ],
    },
    {
      id: "match",
      heading: "A match tells you why",
      blocks: [
        p("Not a score. The reasons, quoted from your profile and the posting, and the gaps it found."),
        { kind: "preview", which: "match", caption: "A match card as it appears in the app (example data)." },
      ],
    },
    {
      id: "set-aside",
      heading: "And what it left out",
      blocks: [
        p("Roles that came close but crossed a dealbreaker are listed with the rule that removed them, so you can loosen a rule if it is too strict."),
        { kind: "preview", which: "set-aside", caption: "The set-aside list (example data)." },
      ],
    },
    {
      id: "resume",
      heading: "Your resume, rewritten for the role, with your say",
      blocks: [
        p("Each change is shown line by line. Accept or reject each one, then approve. For a company hiring through us, the approved resume is what we send. For a public listing, you apply on the company's site yourself."),
        { kind: "preview", which: "diff", caption: "One proposed edit in the review screen (example data)." },
      ],
    },
    {
      id: "privacy",
      heading: "You stay in charge of your profile",
      blocks: [
        list(
          "Companies on the platform can see your profile unless you hide it. You can also block named employers.",
          "Your name, email and phone are shared only when you accept an introduction.",
          "Your conversations are never shown to companies.",
          "Download your data or delete everything from Settings, at any time.",
        ),
      ],
    },
  ],
};

const companies: Page = {
  slug: "companies",
  path: "/companies",
  title: `${name} for companies`,
  description: `Describe a role in your own words and get a short list of people who fit, each with why they fit and why the role might appeal. ${F.feePercent}% of first-year base salary, only on a hire.`,
  eyebrow: "For hiring teams",
  headline: "A short list, with the reasons.",
  lede: "Describe the role the way you would to a friend. Get the people who fit, why each one fits, and why the role might appeal to them. You meet only those who say yes.",
  action: COMPANY_START,
  secondary: { label: "See the fee terms", href: "/pricing" },
  sections: [
    {
      id: "how",
      heading: "How it works",
      blocks: [
        {
          kind: "steps",
          items: [
            { title: "Ask for access", text: "Sign in with your work email and tell us about your company. We review every request before roles can be added." },
            { title: "Describe the role", text: "In your own words, or paste a job description. The agent asks follow-up questions, one at a time, such as what this person will own, and reads the role back for your approval." },
            { title: "Get a short list", text: "Each person has a fit label, their relevant experience, what might be missing, and why the role might appeal to them." },
            { title: "Both sides choose", text: `Ask for an introduction. The person sees why they were picked and decides. Until they say yes you see no name, email or phone. A request with no reply ends after ${I.expiryDays} days.` },
            { title: "Report the hire", text: `If you hire them, report it within ${F.hireReportDays} days with the start date and base salary. The invoice follows from that.` },
          ],
        },
      ],
    },
    {
      id: "shortlist",
      heading: "What a shortlist entry looks like",
      blocks: [{ kind: "preview", which: "shortlist", caption: "One shortlist entry (example data). Names and contact details are not shown before an introduction is accepted." }],
    },
    {
      id: "fair",
      heading: "What we will not do",
      blocks: [
        list(
          "Sell placement. No one can pay to appear on a shortlist.",
          "Show you someone who has hidden their profile or blocked your company.",
          "Share a person's contact details before they accept, or their reason if they decline.",
          `Let one company keep asking: at most ${I.maxPerPersonPerOrg} requests to the same person in ${I.perPersonWindowDays} days.`,
        ),
      ],
    },
    {
      id: "cost",
      heading: "What it costs",
      blocks: [p(`${F.feePercent}% of first-year base salary, only when you hire someone we introduced. Nothing to start, nothing per role, nothing per introduction. The full terms are on the pricing page.`)],
    },
  ],
};

const feeRows = [
  { term: "Fee", value: `${F.feePercent}% of the first-year base salary. Base only: no bonus, commission or equity. Rounded to whole units of the salary's currency.` },
  { term: "When it is owed", value: `Only on a hire of someone ${name} introduced to you. An introduction counts for ${F.introductionValidityMonths} months from the day the person accepted it, for any role at your company.` },
  { term: "Reporting a hire", value: `Report it within ${F.hireReportDays} days of the offer being signed, with the start date and base salary. Later reports are still accepted and marked late.` },
  { term: "Invoice", value: `Raised when you report the hire. Due ${F.invoiceDueDays} days after the offer was signed. Paid by bank transfer; there is no card payment.` },
  { term: "Refund", value: `A full refund if the person resigns, or is let go for performance or conduct, within ${F.refundWindowMonths} months of starting, when you tell us within ${F.refundReportDays} days of their leaving. Other reasons, such as a layoff, are not refunded.` },
  { term: "Someone you already knew", value: `No fee if you were already in contact with the person in the ${F.priorContactMonths} months before the introduction, and you show it within ${F.claimWindowBusinessDays} business days of the introduction.` },
  { term: "Job seekers", value: "Free. Job seekers never pay." },
];

const pricing: Page = {
  slug: "pricing",
  path: "/pricing",
  title: "Pricing",
  description: `Free for job seekers. Companies pay ${F.feePercent}% of first-year base salary, only on a hire, with a ${F.refundWindowMonths}-month refund window.`,
  eyebrow: "Pricing",
  headline: `Free to look. ${F.feePercent}% on a hire.`,
  lede: "Job seekers never pay. Companies pay one fee, only when they hire someone we introduced. These are the exact rules the product applies.",
  action: COMPANY_START,
  secondary: { label: "Looking for a job? Start free", href: CANDIDATE_START.href },
  sections: [
    { id: "terms", heading: "The terms", blocks: [{ kind: "terms", rows: feeRows }] },
    {
      id: "example",
      heading: "An example",
      blocks: [
        p(
          `You hire someone at a base salary of 1,850,000 INR. The fee is ${F.feePercent}%: ${(1_850_000 * F.feePercent / 100).toLocaleString("en-US")} INR. ` +
            `The offer is signed on 1 March 2027, so the invoice is due on ${day(2027, 3, 1 + F.invoiceDueDays)}. ` +
            `They start on 1 April 2027 and resign on 20 June 2027, within ${F.refundWindowMonths} months of starting, ` +
            `so if you tell us by ${day(2027, 6, 20 + F.refundReportDays)} the fee is refunded in full.`,
        ),
      ],
    },
  ],
};

const questions: Page = {
  slug: "questions",
  path: "/questions",
  title: "Questions",
  description: `Straight answers about how ${name} works: who sees your profile, what an introduction shares, where jobs come from, and what deletion removes.`,
  eyebrow: "Questions",
  headline: "Straight answers.",
  lede: "How the product behaves, in plain words. If an answer here is wrong, the product is wrong, and we want to know.",
  sections: [
    {
      id: "seekers",
      heading: "If you are looking for work",
      blocks: [
        {
          kind: "qa",
          items: [
            { q: "Who can see my profile?", a: "Approved companies on the platform, unless you hide it. They see your headline, summary, experience, education, skills, seniority, location and work authorisation. They do not see your name, email, phone, resume file or conversations. You can also block employers by their web domain, which covers their subdomains, and people at your own company never see you." },
            { q: "How do I hide my profile?", a: "Settings, Profile visibility, Hidden. Hidden profiles are left out of every shortlist, and any open introduction request to you is withdrawn." },
            { q: "What does accepting an introduction share?", a: "Your name, email and phone, with that company, for that role. You both get an email. If you decline, the company sees only that you declined, never your reason." },
            { q: "Where do the jobs come from?", a: "Public job boards that companies run on Greenhouse, Lever and Ashby, read every six hours, plus roles that companies post on the platform. For a public listing you apply on the company's own site; for a role posted here, we send the resume you approved." },
            { q: "Why did I get no matches today?", a: "Because nothing new fit. We would rather send nothing than send noise. The set-aside list shows what came close and why it was left out." },
            { q: "Are my dealbreakers really respected?", a: "Yes. Structured dealbreakers, such as work mode or industry, and where you can work from, are hard rules: a role that breaks one is set aside even if the AI liked it. Rules you write in your own words are applied by the AI reading the posting, so check the set-aside list now and then." },
            { q: "Does it apply for me?", a: "Never without you. A tailored resume is used only after you approve it, and only for the role you chose." },
            { q: "Does it cost anything?", a: "No. Job seekers never pay." },
            { q: "What happens when I delete my account?", a: "Your profile, resumes, preferences, matches, conversations, tailored resumes, applications, sessions and files are deleted at once. Two things stay, without your name or any link to you: the record that a company accepted an introduction, and any hire record the company needs for billing." },
            { q: "Can I get a copy of my data?", a: "Yes. Settings, Your data, Download my data gives you one JSON file with everything we hold about you." },
          ],
        },
      ],
    },
    {
      id: "companies",
      heading: "If you are hiring",
      blocks: [
        {
          kind: "qa",
          items: [
            { q: "How do we get access?", a: "Sign in with your work email and ask for access. Each request is reviewed by us before your team can add roles. Your colleagues join by invitation." },
            { q: "Can we pay to see more people, or to be shown first?", a: "No. There is no paid placement on either side." },
            { q: "Why can we not see names before an introduction?", a: "Because the person has not chosen you yet. Contact details are released only when they accept, and only to your company." },
            { q: "What if we already knew the person?", a: `Tell us within ${F.claimWindowBusinessDays} business days of the introduction, with evidence of contact in the ${F.priorContactMonths} months before it, and there is no fee.` },
            { q: "What if the hire does not work out?", a: `If they resign, or you let them go for performance or conduct, within ${F.refundWindowMonths} months of starting, tell us within ${F.refundReportDays} days and the fee is refunded in full.` },
            { q: "How many people can we ask to meet?", a: `Up to ${I.maxOpenPerRole} open requests per role and ${I.maxOpenPerOrg} across your company at once. A request with no reply ends after ${I.expiryDays} days, and your company can ask the same person at most ${I.maxPerPersonPerOrg} times in ${I.perPersonWindowDays} days.` },
          ],
        },
      ],
    },
  ],
};

const DRAFT = "Draft for legal review. Not yet reviewed by a lawyer.";

/** The home page repeats the first questions people ask, word for word from the questions page. */
const HOME_QUESTIONS = ["Where do the jobs come from?", "Why did I get no matches today?", "Are my dealbreakers really respected?", "Does it apply for me?", "Who can see my profile?", "Does it cost anything?"];
{
  const all = questions.sections.flatMap((s) => s.blocks).flatMap((b) => (b.kind === "qa" ? b.items : []));
  home.sections.push({
    id: "questions",
    heading: "Questions people ask first",
    blocks: [{ kind: "qa", items: HOME_QUESTIONS.map((q) => all.find((x) => x.q === q)!) }],
  });
}

const terms: Page = {
  slug: "terms",
  path: "/terms",
  title: "Terms",
  description: `The terms for using ${name}, in plain words. A draft for legal review.`,
  eyebrow: DRAFT,
  headline: "Terms of use",
  lede: `These are the rules for using ${name}. They are written to match how the product actually works. They are a draft and will be reviewed by a lawyer before launch.`,
  draft: true,
  sections: [
    { id: "who", heading: "1. What this is", blocks: [p(`${name} helps people find jobs and helps companies find people. It uses AI to read resumes, job postings and conversations, to suggest matches and explain them, and to draft resume edits. Its suggestions can be wrong. You decide what to apply for, whom to meet and whom to hire.`)] },
    { id: "accounts", heading: "2. Your account", blocks: [list("You sign in with a one-time code sent to your email, or with Google where offered. Keep access to your email safe: it is your key.", "One person per account. Do not sign in as someone else.", "What you upload must be yours to share and true to the best of your knowledge.")] },
    { id: "seekers", heading: "3. If you are looking for work", blocks: [list("Using the product is free.", "Matches are suggestions. We do not promise any number of matches, interviews or offers.", "We send a resume to a company only after you approve it, and only for a role posted on the platform. For public listings you apply yourself.", "You can hide your profile, block employers, download your data or delete your account at any time.")] },
    { id: "companies", heading: "4. If you are hiring", blocks: [list("Access is given per company after we review a request, and we may refuse or end it.", "Use what you learn about candidates only to consider them for your roles. Do not copy profiles out of the product or contact people who have not accepted an introduction through it.", "Do not discriminate unlawfully, and do not use the product to decide about anyone on grounds the law protects.", `The fee terms on the pricing page are part of these terms: ${F.feePercent}% of first-year base salary on a hire of someone introduced to you within ${F.introductionValidityMonths} months, reported within ${F.hireReportDays} days, invoiced and due ${F.invoiceDueDays} days after the offer is signed, with the refund and prior-contact rules stated there.`)] },
    { id: "conduct", heading: "5. What nobody may do", blocks: [list("Break the law, harass anyone, or post false or misleading roles or profiles.", "Try to get around the privacy controls, such as reading contact details before acceptance.", "Scrape the product, overload it, or try to break into it.")] },
    { id: "ai", heading: "6. AI output", blocks: [p("Explanations, labels and resume edits are written by AI models and can be mistaken. Each match lists what to check before you apply for that reason. Resume edits are never used without your approval, and you remain responsible for what your resume says.")] },
    { id: "ending", heading: "7. Ending", blocks: [p("You can delete your account from Settings at any time. We may suspend accounts that break these terms. Fees for hires reported before an account ends remain due.")] },
    { id: "liability", heading: "8. No guarantees", blocks: [p("The product is provided as it is. We work to keep it accurate and available, but we cannot guarantee either, and we are not a party to any job offer or employment. The limits of our liability will be set in the reviewed version of these terms.")] },
    { id: "changes", heading: "9. Changes", blocks: [p("If these terms change in a way that matters, we will tell you by email before the change applies.")] },
  ],
};

const privacy: Page = {
  slug: "privacy",
  path: "/privacy",
  title: "Privacy",
  description: `What ${name} collects, why, who sees it, how AI is used, and how export and deletion work. A draft for legal review.`,
  eyebrow: DRAFT,
  headline: "Privacy",
  lede: "What we collect, why, who sees it, and what you can do about it. Written to match the product as built. A draft for legal review.",
  draft: true,
  sections: [
    { id: "collect", heading: "What we collect", blocks: [list("Your email address, and your name if Google sign-in provides it.", "Your resume file and the profile read from it: experience, education, skills, location, contact details.", "Your conversations with the agent, and the preferences and dealbreakers it records from them.", "Your matches, your feedback on them, tailored resumes and applications.", "For companies: the organisation, its members, roles, shortlists, introductions and hire records.", "Technical records needed to run sign-in: sessions, one-time codes and the IP address a code was requested from (to limit abuse).")] },
    { id: "why", heading: "Why", blocks: [p("Only to run the product: to find and explain matches, to draft resumes, to make introductions and to bill companies for hires. We do not sell data, show ads, or use analytics or tracking scripts. The only cookies are the ones that keep you signed in and protect forms from forgery.")] },
    { id: "who", heading: "Who sees what", blocks: [list("Approved companies see your professional profile (no name, email, phone or resume file) unless you hide it or block them.", "A company sees your name, email and phone only after you accept its introduction, and only that company.", "Companies never see your conversations, your dealbreakers, your set-aside list, or why you declined.", "Our team can see data when needed to run the product, answer support or prevent abuse.")] },
    { id: "ai", heading: "How AI is used", blocks: [p("We send the text needed for each task to OpenAI through its API: your resume to read it, your conversation to reply, a posting and your profile to judge and explain a match, and your resume to draft edits. Profiles and jobs are also turned into numeric vectors for search. We do not train AI models on your data.")] },
    { id: "automated", heading: "Automated decisions", blocks: [p("Matching is automated: software decides which roles you see and which are set aside, and which people appear on a company's shortlist. You can see every set-aside role and the rule that removed it, and change your rules. No decision to hire, reject or contact anyone is made by software: a person on each side chooses.")] },
    { id: "rights", heading: "Export and deletion", blocks: [list("Download: Settings, Your data, Download my data gives one JSON file with your account, profile, resumes, preferences, blocks, matches, conversations, notifications, tailored resumes, applications and introductions.", "Delete: type your email to confirm, and every row and file about you is deleted at once, and you are signed out everywhere.", "After deletion, a company keeps only the fact that an accepted introduction or a hire happened, with no name and no link to you, because billing depends on it.")] },
    { id: "keep", heading: "How long we keep it", blocks: [p("Until you delete your account. Sign-in sessions end after 30 days without use and 90 days after sign-in at the latest. Fixed retention periods for inactive accounts will be set in the reviewed version of this policy.")] },
    { id: "where", heading: "Where", blocks: [p("We accept users from any country. Data is processed by us and by OpenAI as described above. Where the data is stored, and the legal basis for each use in your country, will be stated in the reviewed version.")] },
    { id: "contact", heading: "Questions", blocks: [p("Ask us through the address in the emails we send you. We will answer in plain words.")] },
  ],
};

export const PAGES: Record<Page["slug"], Page> = { home, companies, pricing, questions, terms, privacy };
export const PAGE_LIST: Page[] = Object.values(PAGES);

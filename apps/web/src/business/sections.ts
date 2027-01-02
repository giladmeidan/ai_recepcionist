// The sections of a business's details, in the order of the landing page. The names are the addresses
// (`/businesses/<id>/details/<section>`) and the keys of `Details.sections`.
import type { Brain } from "../api/brain";

export const SECTIONS = [
  "contact",
  "hours",
  "services",
  "staff",
  "policies",
  "faqs",
  "preferences",
] as const;

export type Section = (typeof SECTIONS)[number];

// The section an address names, or null.
export const parseSection = (value: string): Section | null =>
  SECTIONS.find((section) => section === value) ?? null;

// The receptionist's settings (T211), with no locale: where the preferences section lives now.
export const receptionistPath = (businessId: string) => `/businesses/${businessId}/receptionist`;

// Publishing (T307), with no locale: the gates, what changes, the history and the restore.
export const publishPath = (businessId: string) => `/businesses/${businessId}/publish`;

// The scenarios the owner runs on the draft before publishing (T306), with no locale: the publish gate links here.
export const simulationPath = (businessId: string) => `/businesses/${businessId}/simulation`;

// The business's connections (T303), with no locale: the Google Calendar card.
export const integrationsPath = (businessId: string) => `/businesses/${businessId}/integrations`;

// Our own diary (T349), with no locale: one day of it, or today.
export const diaryPath = (businessId: string, day?: string) =>
  `/businesses/${businessId}/diary${day ? `?day=${day}` : ""}`;

// Who waits for a time in it (T394), with no locale.
export const waitlistPath = (businessId: string) => `/businesses/${businessId}/diary/waitlist`;

// Who works in our own diary (T348), with no locale.
export const staffPath = (businessId: string) => `/businesses/${businessId}/diary/staff`;

// The draft of our own diary that the setup offers (T351), with no locale.
export const diaryDraftPath = (businessId: string) => `/businesses/${businessId}/diary/draft`;

// The booking rules of our own diary and the templates they start from (T350), with no locale.
export const diarySettingsPath = (businessId: string) => `/businesses/${businessId}/diary/settings`;

// The switch between Google Calendar and our own diary (T354), with no locale.
export const diarySwitchPath = (businessId: string) => `/businesses/${businessId}/diary/switch`;

// The gift of a regular customer (T373), with no locale.
export const giftPath = (businessId: string) => `/businesses/${businessId}/diary/gift`;

// The business's billing (T452), with no locale: the subscription and the details for a tax invoice.
export const billingPath = (businessId: string) => `/businesses/${businessId}/billing`;
// Adding or replacing the card (T460): the consent step, and the demo's marked test page (the API answers the same
// path, `card_page_path`).
export const billingCardPath = (businessId: string) => `${billingPath(businessId)}/card`;
export const testCardPath = (businessId: string) => `${billingPath(businessId)}/test-card`;

// The details page of a business, or one section of it, with no locale. `businessId` is a checked id. The
// preferences section has a screen of its own (T211): every link to it, and every page that returns to it, goes
// there, and `/details/preferences` is only a redirect.
export function detailsPath(businessId: string, section?: Section): string {
  if (section === "preferences") return receptionistPath(businessId);
  const path = `/businesses/${businessId}/details`;
  return section ? `${path}/${section}` : path;
}

// The page of one suggestion, with no locale.
export const suggestionPath = (businessId: string, proposalId: string) =>
  `${detailsPath(businessId)}/suggestions/${proposalId}`;

// What a section's row says is in it: counts, each with its key of `Details.counts`; `"filled"` for a
// section that is one row of the Brain and not a list. No counts is "not filled in".
type Count = {
  of: "weekdays" | "dates" | "services" | "staff" | "policies" | "faqs";
  count: number;
};

const counted = (of: Count["of"], list: unknown[]): Count[] =>
  list.length > 0 ? [{ of, count: list.length }] : [];

// Saving the form empty still stores a row, whose languages are then the default: that is not filled in.
const hasPreferences = (stored: Brain["preferences"]) =>
  stored != null &&
  [
    stored.greeting,
    stored.tone,
    stored.reply_length,
    stored.topics_to_avoid,
    stored.handoff_rules,
    stored.languages?.find((language) => language !== "he"),
  ].some((value) => value != null);

export function filledIn(section: Section, brain: Brain): Count[] | "filled" {
  switch (section) {
    case "contact":
      return brain.location ? "filled" : [];
    case "hours": {
      const dates = brain.hours.filter((day) => day.on_date != null);
      const weekdays = brain.hours.length - dates.length;
      // With dated days only, "0 of 7 days" is said too: the week is what publishing needs.
      return brain.hours.length === 0
        ? []
        : [{ of: "weekdays", count: weekdays }, ...counted("dates", dates)];
    }
    case "services":
      return counted("services", brain.services);
    case "staff":
      return counted("staff", brain.employees);
    case "policies":
      return counted("policies", brain.policies);
    case "faqs":
      return counted("faqs", brain.faqs);
    case "preferences":
      return hasPreferences(brain.preferences) ? "filled" : [];
  }
}

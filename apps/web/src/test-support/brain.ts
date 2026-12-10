// A filled-in Brain as the API answers it, for the tests of the details forms. Not imported by app code.
import type { Brain } from "../api/brain";
import { ID } from "./businesses";

const meta = { source: "owner", updated_at: "2026-12-03T10:00:00Z" } as const;
const entryId = (n: number) => `22222222-2222-4222-8222-22222222222${n}`;
const day = {
  is_closed: false,
  opens_at: null,
  closes_at: null,
  break_starts_at: null,
  break_ends_at: null,
  note: null,
};

export const ENTRY = {
  services: entryId(1),
  staff: entryId(2),
  faqs: entryId(3),
  dates: entryId(4),
  weekday: entryId(5),
} as const;

export const BRAIN: Brain = {
  business_id: ID,
  location: {
    ...meta,
    city: "חולון",
    street: "סוקולוב 10",
    phone: "03-5550000",
    email: null,
    website: null,
    arrival_notes: "קומה ב",
  },
  services: [
    {
      ...meta,
      id: ENTRY.services,
      name: "תספורת",
      description: null,
      price_kind: "from",
      price_amount: "180.50",
      duration_minutes: 45,
    },
  ],
  employees: [
    { ...meta, id: ENTRY.staff, name: "נועה", role: "ספרית", specialties: null, notes: null },
  ],
  faqs: [{ ...meta, id: ENTRY.faqs, question: "יש חניה?", answer: "כן, ברחוב." }],
  hours: [
    {
      ...meta,
      ...day,
      id: ENTRY.weekday,
      weekday: 0,
      on_date: null,
      opens_at: "09:00",
      closes_at: "18:00",
      break_starts_at: "13:00",
      break_ends_at: "14:00",
    },
    { ...meta, ...day, id: entryId(6), weekday: 6, on_date: null, is_closed: true, note: "שבת" },
    {
      ...meta,
      ...day,
      id: ENTRY.dates,
      weekday: null,
      on_date: "2027-04-21",
      is_closed: true,
      note: "ערב חג",
    },
  ],
  policies: [
    { ...meta, id: entryId(7), topic: "cancellation", statement: "עד 24 שעות מראש." },
    { ...meta, id: entryId(8), topic: "refunds", statement: "אין החזרים." },
  ],
  preferences: {
    ...meta,
    tone: "חם",
    reply_length: "short",
    greeting: null,
    languages: ["he", "en"],
    topics_to_avoid: null,
    handoff_rules: null,
  },
  // Chosen, not the defaults: so that a form that starts from it and sends it back is seen to change nothing.
  configuration: {
    ...meta,
    take_message: true,
    handoff: true,
    capture_lead: true,
    book: true,
    upselling: false,
    outside_hours: "message_only",
    handoff_rules: [
      { condition: "complaint", action: "take_message" },
      { condition: "asks_for_person", action: "hand_off" },
    ],
  },
  calendar: "none",
};

export const EMPTY_BRAIN: Brain = {
  business_id: ID,
  location: null,
  services: [],
  employees: [],
  faqs: [],
  hours: [],
  policies: [],
  preferences: null,
  configuration: null,
  calendar: "none",
};

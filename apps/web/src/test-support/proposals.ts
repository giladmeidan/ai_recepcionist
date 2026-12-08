// What was suggested and changed, as the API answers it. Not imported by app code.
import type { BrainChange, Origin, Proposals, Waiting } from "../api/proposals";
import { BRAIN, ENTRY } from "./brain";

export const ME = "99999999-9999-4999-8999-999999999999";
export const CHANGE = "33333333-3333-4333-8333-333333333331";

export const change = (over: object = {}): BrainChange => ({
  change_id: CHANGE,
  kind: "service",
  entries: [{ entry_id: ENTRY.services, what: "changed", name: "תספורת" }],
  changed_by: ME,
  changed_at: "2026-12-04T08:00:00Z",
  undoable: true,
  ...over,
});

export const origin = (over: object = {}): Origin => ({
  kind: "service",
  entry_id: ENTRY.services,
  proposal_id: "44444444-4444-4444-8444-444444444441",
  edited: false,
  approved_at: "2026-12-04T08:00:00Z",
  source: "website",
  source_name: "salon.example",
  source_place: "https://salon.example/prices",
  quote: "תספורת – 180.50 ₪",
  source_date: "2026-12-04",
  source_date_kind: "read",
  confidence: "high",
  suggested: {},
  ...over,
});

export const proposalId = (n: number) => `55555555-5555-4555-8555-55555555555${n}`;

// A new service with a price, that may go in bulk. `over` is as the API would have it: nothing here computes.
export const waiting = (over: object = {}): Waiting =>
  ({
    id: proposalId(1),
    kind: "service",
    entry_id: null,
    note: null,
    before: null,
    after: {
      name: "קיצוץ קצוות",
      description: null,
      price_kind: "fixed",
      price_amount: "70.00",
      duration_minutes: 20,
    },
    blocks: [],
    disagrees_with: [],
    same_as: [],
    similar: [],
    price_warning: null,
    created_at: "2026-12-04T08:00:00Z",
    source: "website",
    source_name: "salon.example",
    source_place: "https://salon.example/prices",
    quote: "קיצוץ קצוות – 70 ₪",
    source_date: "2026-12-04",
    source_date_kind: "read",
    confidence: "high",
    suggested: { name: "קיצוץ קצוות", price_kind: "fixed", price_amount: "70.00" },
    ...over,
  }) as Waiting;

// What the Brain was when it was shown, to the microsecond.
export const SEEN = "2026-12-04T08:00:00.123456+00:00";

// A price that replaces the one of `BRAIN`.
export const replaced = (over: object = {}): Waiting => {
  const before = { ...BRAIN.services[0]!, updated_at: SEEN };
  return waiting({
    id: proposalId(2),
    entry_id: before.id,
    before,
    after: { ...waiting().after, name: before.name, price_kind: "from", price_amount: "200.00" },
    blocks: ["replaces_value"],
    suggested: { name: before.name, price_kind: "from", price_amount: "200.00" },
    ...over,
  });
};

export const proposals = (over: Partial<Proposals> = {}): Proposals => ({
  waiting: [],
  more: false,
  origins: [],
  changes: [],
  ...over,
});

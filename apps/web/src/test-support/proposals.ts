// What was suggested and changed, as the API answers it. Not imported by app code.
import type { BrainChange, Origin, Proposals } from "../api/proposals";
import { ENTRY } from "./brain";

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

export const proposals = (over: Partial<Proposals> = {}): Proposals => ({
  waiting: [],
  more: false,
  origins: [],
  changes: [],
  ...over,
});

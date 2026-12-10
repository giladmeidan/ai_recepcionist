import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// What was suggested for the Brain and what was changed in it. As in `brain.ts`, the types are the contract's
// and the guards are shallow.
type Schemas = components["schemas"];

export type Proposals = Schemas["ProposalsView"];
// One suggestion that waits for a decision.
export type Waiting = Proposals["waiting"][number];
export type NotApproved = Schemas["NotApproved"];
export type Origin = Schemas["Origin"];
export type BrainChange = Schemas["OwnerChangeView"];
// Why a change cannot be undone: the `type` of the API's one detail.
export type UndoRefusal = "already_undone" | "changed_again" | "key_taken" | "list_full";

// An edited approval sends the whole entry: the kind's own body, as the forms do.
export type EditedEntry = {
  location: { kind: "location"; body: Schemas["LocationData"] };
  hours: { kind: "hours"; body: Schemas["HoursData"] };
  service: { kind: "service"; body: Schemas["ServiceData"] };
  employee: { kind: "employee"; body: Schemas["EmployeeData"] };
  policy: { kind: "policy"; body: Schemas["PolicyData"] };
  faq: { kind: "faq"; body: Schemas["FaqData"] };
  preferences: { kind: "preferences"; body: Schemas["PreferencesData"] };
}[Schemas["ReviewKind"]];

// Why a decision was not made, and nothing written: it was already decided (`decided`), the entry is not what
// the person was shown (`changed`), or as it is it is not a whole entry (`incomplete`).
export type DecisionRefusal = "decided" | "changed" | "incomplete";
export type DecisionResult =
  { status: "ok" } | { status: "refused"; reason: DecisionRefusal } | WriteFailure;

const UNDO_REFUSALS = {
  already_undone: true,
  changed_again: true,
  key_taken: true,
  list_full: true,
} satisfies Record<UndoRefusal, true>;

function toProposals(value: unknown): Proposals | null {
  if (!isRecord(value) || typeof value.more !== "boolean") return null;
  const { waiting, origins, changes } = value;
  return [waiting, origins, changes].every(Array.isArray) ? (value as Proposals) : null;
}

// What waits for a decision, where the Brain's entries came from, and its last changes.
export async function readProposals(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; proposals: Proposals } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/proposals`;
  const result = await read(route, accessToken, options, toProposals);
  return result.status === "ok" ? { status: "ok", proposals: result.value } : result;
}

// How many suggestions wait for a decision.
export async function countWaiting(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; waiting: number } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `/v1/businesses/${businessId}/proposals/count`,
    accessToken,
    options,
    (body) =>
      isRecord(body) && Number.isInteger(body.waiting) ? { waiting: body.waiting as number } : null,
  );
  return result.status === "ok" ? { status: "ok", waiting: result.value.waiting } : result;
}

// Takes back one save: every entry it changed, or none.
export async function undoChange(
  accessToken: string,
  businessId: string,
  changeId: string,
  options: Options = {},
): Promise<{ status: "ok" } | { status: "refused"; reason: UndoRefusal } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  if (!UUID_PATTERN.test(changeId)) return { status: "not_found" };
  const route = `/v1/businesses/${businessId}/brain/changes/${changeId}/undo`;
  const result = await send("POST", route, accessToken, options, 204);
  if (result.status === "ok") return { status: "ok" };
  if (result.status !== "refused") return result;
  const reason = (Object.keys(UNDO_REFUSALS) as UndoRefusal[]).find((known) =>
    result.types.includes(known),
  );
  return reason ? { status: "refused", reason } : { status: "error" };
}

async function decide(
  accessToken: string,
  businessId: string,
  proposalId: string,
  decision: string,
  options: Options,
  body?: unknown,
): Promise<DecisionResult> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  if (!UUID_PATTERN.test(proposalId)) return { status: "not_found" };
  const route = `/v1/businesses/${businessId}/proposals/${proposalId}/${decision}`;
  const result = await send("POST", route, accessToken, options, 204, body);
  if (result.status === "ok") return { status: "ok" };
  if (result.status !== "refused") return result;
  switch (result.types[0]) {
    case "proposal_decided":
      return { status: "refused", reason: "decided" };
    case "proposal_changed":
      return { status: "refused", reason: "changed" };
    case "proposal_incomplete":
      return { status: "refused", reason: "incomplete" };
    default:
      return { status: "error" };
  }
}

// Puts one suggestion in the Brain: as it is, or the whole entry `edited` in its place. `seen` is what the person
// was shown: the `updated_at` of `before` exactly as the API gave it (a `Date` would lose its microseconds), or
// "none" when there was no entry.
// `alsoClose` (T209) are the other suggestions of its set that the person was shown: decided in the same step, each
// approved with no change when the Brain now says all of it, else rejected.
export function approveProposal(
  accessToken: string,
  businessId: string,
  proposalId: string,
  seen: string,
  edited: EditedEntry | null = null,
  alsoClose: readonly string[] = [],
  options: Options = {},
): Promise<DecisionResult> {
  const kind = edited ? `/${edited.kind}` : "";
  const query = new URLSearchParams({ seen_updated_at: seen });
  for (const id of alsoClose) query.append("also_close", id);
  const decision = `approve${kind}?${query}`;
  return decide(accessToken, businessId, proposalId, decision, options, edited?.body);
}

// Closes one suggestion, and with `alsoClose` the others of its set. The Brain is not touched. `seen` is sent by "keep
// what is in the Brain": the entry as the person was shown it, checked by the API.
export function rejectProposal(
  accessToken: string,
  businessId: string,
  proposalId: string,
  settle: { alsoClose?: readonly string[]; seen?: string } = {},
  options: Options = {},
): Promise<DecisionResult> {
  const query = new URLSearchParams();
  for (const id of settle.alsoClose ?? []) query.append("also_close", id);
  if (settle.seen !== undefined) query.append("seen_updated_at", settle.seen);
  const decision = query.size > 0 ? `reject?${query}` : "reject";
  return decide(accessToken, businessId, proposalId, decision, options);
}

// Says a near name is the same service or employee: the suggestion takes the key of the entry or of the other
// suggestion, and so does each of `alsoLink`, the rest of its line. Nothing is approved.
export function linkProposal(
  accessToken: string,
  businessId: string,
  proposalId: string,
  to: { entry_id: string } | { proposal_id: string },
  alsoLink: readonly string[] = [],
  options: Options = {},
): Promise<DecisionResult> {
  const [target] = Object.values(to);
  if (!UUID_PATTERN.test(target ?? "")) return Promise.resolve({ status: "not_found" });
  const body = alsoLink.length > 0 ? { ...to, also_link: alsoLink } : to;
  return decide(accessToken, businessId, proposalId, "link", options, body);
}

// Approves many as they are. What has to be decided alone stays, with its reason.
export async function approveMany(
  accessToken: string,
  businessId: string,
  proposalIds: string[],
  options: Options = {},
): Promise<{ status: "ok"; approved: string[]; notApproved: NotApproved[] } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/proposals/bulk-approve`;
  const body = { proposal_ids: proposalIds };
  const result = await send("POST", route, accessToken, options, 200, body);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const { approved, not_approved: notApproved } = isRecord(result.body) ? result.body : {};
  if (Array.isArray(approved) && Array.isArray(notApproved)) {
    return {
      status: "ok",
      approved: approved as string[],
      notApproved: notApproved as NotApproved[],
    };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

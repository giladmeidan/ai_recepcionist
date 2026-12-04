import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// What was suggested for the Brain and what was changed in it. As in `brain.ts`, the types are the contract's
// and the guards are shallow.
type Schemas = components["schemas"];

export type Proposals = Schemas["ProposalsView"];
export type Origin = Schemas["Origin"];
export type BrainChange = Schemas["OwnerChangeView"];
// Why a change cannot be undone: the `type` of the API's one detail.
export type UndoRefusal = "already_undone" | "changed_again" | "key_taken" | "list_full";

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

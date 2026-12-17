import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// Publishing (T307): what the owner is shown before it (the draft's hash, the release gates, what changes, the
// history), the publish itself and the restore of an earlier version. Types are the contract's; the guards are
// shallow, the API checked every field.
type Schemas = components["schemas"];

export type PublishView = Schemas["PublishView"];
export type Gate = Schemas["GateResult"];
export type GateId = Schemas["GateId"];
export type ChangeRow = Schemas["Change"];
export type HistoryEntry = Schemas["HistoryEntry"];

const GATE_IDS: readonly string[] = [
  "document",
  "critical_facts",
  "critical_conflicts",
  "handoff",
  "calendar",
  "whatsapp",
  "simulation",
] satisfies GateId[];

function toView(body: unknown): PublishView | null {
  if (!isRecord(body)) return null;
  const { draft_hash, gates, history, changes, live } = body;
  if (typeof draft_hash !== "string" || !Array.isArray(gates) || !Array.isArray(history)) {
    return null;
  }
  if (!Number.isInteger(body.next_version) || typeof body.unchanged !== "boolean") return null;
  if (changes != null && !(isRecord(changes) && Array.isArray(changes.rows))) return null;
  if (live != null && !(isRecord(live) && Number.isInteger(live.version))) return null;
  return { ...body, changes: changes ?? null, live: live ?? null } as PublishView;
}

// The publish view: the draft as a hash, each gate, what changes from the live version (null before the first
// publish) and the history. Any member may read it.
export async function readPublishView(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; view: PublishView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(
    `/v1/businesses/${businessId}/snapshots/publish`,
    accessToken,
    options,
    toView,
  );
  return result.status === "ok" ? { status: "ok", view: result.value } : result;
}

// What stopped a publish: `changed` (what was approved is no longer the draft) or the gates that are not
// passed, each with the codes that stop it.
export type PublishRefusal =
  { reason: "changed" } | { reason: "gates"; gates: { id: GateId; items: string[] }[] };

export type PublishResult =
  // `created` is false when nothing changed since `version` was published.
  | { status: "ok"; created: boolean; version: number }
  | { status: "refused"; refusal: PublishRefusal }
  | WriteFailure;

// Publishes the draft whose hash the owner approved.
export async function publishVersion(
  accessToken: string,
  businessId: string,
  approvedHash: string,
  options: Options = {},
): Promise<PublishResult> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/snapshots`;
  const result = await send("POST", route, accessToken, options, 200, {
    approved_hash: approvedHash,
  });
  if (result.status === "refused") {
    if (result.types.includes("draft_changed")) {
      return { status: "refused", refusal: { reason: "changed" } };
    }
    const gates = result.details.flatMap(({ loc, type }) =>
      typeof type === "string" && GATE_IDS.includes(type)
        ? [
            {
              id: type as GateId,
              items: loc.slice(1).filter((item): item is string => typeof item === "string"),
            },
          ]
        : [],
    );
    // A refusal nobody can explain is the general error, never an empty list.
    return gates.length > 0
      ? { status: "refused", refusal: { reason: "gates", gates } }
      : { status: "error" };
  }
  if (result.status !== "ok") return result;
  const answer = isRecord(result.body) ? result.body : {};
  const snapshot = isRecord(answer.snapshot) ? answer.snapshot : {};
  if (typeof answer.created === "boolean" && Number.isInteger(snapshot.version)) {
    return { status: "ok", created: answer.created, version: snapshot.version as number };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

export type RollbackResult =
  // `changed` is false when that version was already live.
  { status: "ok"; changed: boolean; version: number } | WriteFailure;

// Makes an earlier version live. Never gated.
export async function rollbackVersion(
  accessToken: string,
  businessId: string,
  version: number,
  options: Options = {},
): Promise<RollbackResult> {
  if (!UUID_PATTERN.test(businessId) || !Number.isInteger(version) || version < 1) {
    return { status: "error" };
  }
  const route = `/v1/businesses/${businessId}/snapshots/rollback`;
  const result = await send("POST", route, accessToken, options, 200, { version });
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const answer = isRecord(result.body) ? result.body : {};
  const snapshot = isRecord(answer.snapshot) ? answer.snapshot : {};
  if (typeof answer.changed === "boolean" && Number.isInteger(snapshot.version)) {
    return { status: "ok", changed: answer.changed, version: snapshot.version as number };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

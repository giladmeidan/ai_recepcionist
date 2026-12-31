import "server-only";
import { saveBrain, type Brain } from "../api/brain";

// Suggested lengths written to the Brain through its own route (T350's template, T351's draft), each only where the
// treatment still has none. `diary` may not write the Brain (ADR-024), so the web does it.

// Why a length was not saved. "gone": the treatment was deleted meanwhile.
export type LengthProblem = "too_many" | "forbidden" | "unavailable" | "gone" | "error";

export type LengthsSaved = {
  saved: { name: string; minutes: number }[];
  failed: { name: string; why: LengthProblem }[];
  // Treatments that had a length by the time of saving.
  skipped: string[];
};

// `name` is what the screen called the treatment: all that is left to say of one that was deleted.
export type Length = { id: string; minutes: number; name: string };

export async function saveLengths(
  accessToken: string,
  businessId: string,
  services: Brain["services"],
  lengths: Length[],
): Promise<({ status: "ok" } & LengthsSaved) | { status: "unauthenticated" }> {
  const done: LengthsSaved = { saved: [], failed: [], skipped: [] };
  for (const { id, minutes, name: seen } of lengths) {
    const service = services.find((one) => one.id === id);
    if (service === undefined) {
      done.failed.push({ name: seen, why: "gone" });
      continue;
    }
    const { name, description, price_kind, price_amount } = service;
    if ((service.duration_minutes ?? null) !== null) {
      done.skipped.push(name);
      continue;
    }
    const result = await saveBrain(accessToken, businessId, {
      method: "PUT",
      list: "services",
      entryId: id,
      body: { name, description, price_kind, price_amount, duration_minutes: minutes },
    });
    if (result.status === "ok") done.saved.push({ name, minutes });
    else if (result.status === "unauthenticated") return { status: "unauthenticated" };
    else {
      const why =
        result.status === "forbidden" || result.status === "unavailable"
          ? result.status
          : result.status === "error" && result.tooMany
            ? "too_many"
            : "error";
      done.failed.push({ name, why });
    }
  }
  return { status: "ok", ...done };
}

import type { SuggestedGift } from "../api/diary-gift";

// The browser's side of the AI's suggestion (T373): one POST to the page's own route. Not a transition: React holds a
// transition's screen until every other one has ended, so a save would still seem to wait for the model.

export type AiState =
  | { status: "idle" }
  // The AI's answer; null: it did not suggest this time. Nothing was saved.
  | { status: "suggested"; suggestion: SuggestedGift | null }
  | {
      status:
        "signed_out" | "forbidden" | "gone" | "diary_off" | "too_many" | "unavailable" | "error";
    };

const FAILED = {
  401: "signed_out",
  403: "forbidden",
  404: "gone",
  409: "diary_off",
  429: "too_many",
  503: "unavailable",
} as const;

export async function askGiftSuggestion(
  url: string,
  fetcher: typeof fetch = fetch,
): Promise<AiState> {
  let response: Response;
  try {
    response = await fetcher(url, { method: "POST" });
  } catch {
    return { status: "unavailable" };
  }
  if (!response.ok) {
    return { status: FAILED[response.status as keyof typeof FAILED] ?? "error" };
  }
  const body: unknown = await response.json().catch(() => null);
  const suggestion =
    typeof body === "object" && body !== null ? (body as { suggestion?: unknown }).suggestion : 0;
  return suggestion === null || typeof suggestion === "object"
    ? { status: "suggested", suggestion: suggestion as SuggestedGift | null }
    : { status: "error" };
}

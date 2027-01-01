// The words of what a tool did, by the `result` the API stores. An action this page does not know is "other":
// the owner is told something happened, never a raw name.
const KNOWN = {
  message_taken: "message_taken",
  handed_off: "handed_off",
  booked: "booked",
  lead_captured: "lead_captured",
  moved: "moved",
  cancelled: "cancelled",
} as const;
export type ActionWords = (typeof KNOWN)[keyof typeof KNOWN] | "other";

export function actionWords(result: string): ActionWords {
  return Object.hasOwn(KNOWN, result) ? KNOWN[result as keyof typeof KNOWN] : "other";
}

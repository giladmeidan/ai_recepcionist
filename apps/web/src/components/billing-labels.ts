// The labels the billing screen shares (T453, T455).

// The label of a catalog metric. A code the screen does not know yet is shown as it is, never hidden: a metric
// added to the catalog shows up here before anyone has named it.
export const METRIC_LABELS: Record<string, "whatsappPart" | "turn" | "booking"> = {
  "whatsapp.outbound_part": "whatsappPart",
  "receptionist.turn": "turn",
  "booking.confirmed": "booking",
};

// The reason the close gives a credit it carried to the next period (a code, not a sentence: the screen words it).
export const CARRY_FORWARD_REASON = "carry_forward";

const DAY = 86_400_000;

// A local date ("2026-12-16") is a calendar day, not an instant: it is written in UTC so no zone moves it.
export const day = (value: string) => new Date(`${value}T00:00:00Z`);

// The last day of a half-open range that ends on `endDay`.
export const lastDayBefore = (endDay: string) => new Date(day(endDay).getTime() - DAY);

// The billing details' fields and the save action's states (T452). Not a "use server" module, so the
// client form can import the list itself.

export const BILLING_FIELDS = ["legal_name", "tax_number", "address", "billing_email"] as const;
export type BillingField = (typeof BILLING_FIELDS)[number];
export type BillingValues = Record<BillingField, string>;

export type BillingSaveState =
  | { status: "idle" }
  // What the API stored (the tax number without its spaces and dashes), so the form shows it.
  | { status: "saved"; values: BillingValues }
  | { status: "invalid"; values: BillingValues; fields: string[] }
  | { status: "forbidden" | "gone" | "unavailable" | "error"; values?: BillingValues };

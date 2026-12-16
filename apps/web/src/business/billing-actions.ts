"use server";

import { refresh } from "next/cache";
import { saveBillingAccount, type AccountUpdate } from "../api/billing";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { billingPath } from "./sections";

// "שמירה" on the billing details (T452). The form holds `locale` and `business`; the API decides who may (the owner
// and an administrator) and checks every field. What was typed comes back with a refusal, so it is not lost.

export const BILLING_FIELDS = ["legal_name", "tax_number", "address", "billing_email"] as const;
export type BillingField = (typeof BILLING_FIELDS)[number];
export type BillingValues = Record<BillingField, string>;

export type BillingSaveState =
  | { status: "idle" }
  // What the API stored (the tax number without its spaces and dashes), so the form shows it.
  | { status: "saved"; values: BillingValues }
  | { status: "invalid"; values: BillingValues; fields: string[] }
  | { status: "forbidden" | "gone" | "unavailable" | "error"; values?: BillingValues };

function typed(formData: FormData): BillingValues {
  const text = (name: BillingField) => {
    const value = formData.get(name);
    return typeof value === "string" ? value : "";
  };
  return {
    legal_name: text("legal_name"),
    tax_number: text("tax_number"),
    address: text("address"),
    billing_email: text("billing_email"),
  };
}

export async function saveBillingAccountAction(
  _previous: BillingSaveState,
  formData: FormData,
): Promise<BillingSaveState> {
  const context = await openAction(formData, billingPath);
  const values = typed(formData);
  // Auth being down, or a form with no business: say so, and keep what was typed.
  if (context.status !== "ok") return { status: context.status, values };
  const details: AccountUpdate = { ...values };
  const result = await saveBillingAccount(context.accessToken, context.businessId, details);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  switch (result.status) {
    case "ok":
      refresh();
      return {
        status: "saved",
        values: {
          legal_name: result.account.legal_name ?? "",
          tax_number: result.account.tax_number ?? "",
          address: result.account.address ?? "",
          billing_email: result.account.billing_email ?? "",
        },
      };
    case "invalid":
      return { status: "invalid", values, fields: result.fields };
    case "forbidden":
    case "unavailable":
      return { status: result.status, values };
    case "not_found":
      return { status: "gone", values };
    default:
      return { status: "error", values };
  }
}

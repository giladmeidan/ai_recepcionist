"use server";

import { refresh } from "next/cache";
import { saveBillingAccount, type AccountUpdate } from "../api/billing";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "./action-context";
import { billingPath } from "./sections";

// "שמירה" on the billing details (T452). The form holds `locale` and `business`; the API decides who may (the owner
// and an administrator) and checks every field. What was typed comes back with a refusal, so it is not lost.

import type { BillingField, BillingSaveState, BillingValues } from "./billing-fields";

// A "use server" module may export only async functions: the fields and the state types live in
// `billing-fields.ts`, which the client form imports (an exported array here reaches the client as a
// server reference, not an array: CI's e2e of 2026-12-16).
export type { BillingField, BillingSaveState, BillingValues } from "./billing-fields";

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

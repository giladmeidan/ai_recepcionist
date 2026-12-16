"use client";

import { useActionState, useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Card, FieldError, Input, Label } from "@aibos/ui";
import type { AccountView } from "../api/billing";
import {
  BILLING_FIELDS,
  saveBillingAccountAction,
  type BillingField,
  type BillingSaveState,
  type BillingValues,
} from "../business/billing-actions";
import { orUnavailable } from "../business/or-unavailable";
import { SubmitButton } from "./submit-button";

// The buyer's details for a tax invoice (T452): legal name, tax number, address and the address invoices are sent to.
// The owner and an administrator edit them; the API checks each field and answers with the ones it refused.
const START: BillingSaveState = { status: "idle" };
const save = orUnavailable<BillingSaveState>(saveBillingAccountAction, () => ({
  status: "unavailable",
}));

const INPUT_TYPES: Record<BillingField, string> = {
  legal_name: "text",
  tax_number: "text",
  address: "text",
  billing_email: "email",
};

export function BillingAccountForm({
  businessId,
  account,
}: {
  businessId: string;
  account: AccountView;
}) {
  const t = useTranslations("Billing.account");
  const locale = useLocale();
  const id = useId();
  const [state, action] = useActionState(save, START);
  const shown: BillingValues =
    "values" in state && state.values
      ? state.values
      : {
          legal_name: account.legal_name ?? "",
          tax_number: account.tax_number ?? "",
          address: account.address ?? "",
          billing_email: account.billing_email ?? "",
        };
  const refused = state.status === "invalid" ? state.fields : [];
  const message =
    state.status === "saved"
      ? null
      : state.status === "idle" || state.status === "invalid"
        ? null
        : t(`problems.${state.status}`);
  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold">{t("title")}</h2>
        <p className="text-sm text-muted-foreground">{t("lead")}</p>
      </div>
      <form action={action} className="flex max-w-2xl flex-col gap-4" noValidate>
        <input type="hidden" name="locale" value={locale} />
        <input type="hidden" name="business" value={businessId} />
        {BILLING_FIELDS.map((name) => {
          const bad = refused.includes(name);
          return (
            <div key={name} className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-${name}`}>{t(`fields.${name}`)}</Label>
              <Input
                id={`${id}-${name}`}
                name={name}
                type={INPUT_TYPES[name]}
                defaultValue={shown[name]}
                inputMode={name === "tax_number" ? "numeric" : undefined}
                dir={name === "billing_email" || name === "tax_number" ? "ltr" : undefined}
                aria-invalid={bad || undefined}
                aria-describedby={bad ? `${id}-${name}-error` : undefined}
              />
              <FieldError id={`${id}-${name}-error`} role="alert">
                {bad ? t(`problems.${name}`) : null}
              </FieldError>
            </div>
          );
        })}
        <div role="status" className={state.status === "saved" ? "text-sm" : "sr-only"}>
          {state.status === "saved" ? t("saved") : null}
        </div>
        {message !== null && (
          <Alert tone="danger" role="alert">
            <p>{message}</p>
          </Alert>
        )}
        <div>
          <SubmitButton label={t("save")} pendingLabel={t("saving")} />
        </div>
      </form>
    </Card>
  );
}

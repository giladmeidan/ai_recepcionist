"use client";

import { useActionState, useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Card, FieldError, FieldHint, Input, Label } from "@aibos/ui";
import type { AccountView } from "../api/billing";
import { saveBillingAccountAction } from "../business/billing-actions";
import {
  BILLING_FIELDS,
  type BillingField,
  type BillingSaveState,
  type BillingValues,
} from "../business/billing-fields";
import { orUnavailable } from "../business/or-unavailable";
import { SubmitButton } from "./submit-button";

// The buyer's details for a tax invoice (T452): legal name, tax number, address and the address invoices are sent to.
// The owner and an administrator edit them; the API checks each field and answers with the ones it refused. What was
// typed stays after a refusal; after a save the fields show what was stored (the tax number comes back without its
// spaces and dashes). The "saved" notice goes away as soon as a field is edited again.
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
const AUTOCOMPLETE: Record<BillingField, string> = {
  legal_name: "organization",
  tax_number: "off",
  address: "street-address",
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
  const [state, action, pending] = useActionState(save, START);
  // Whether a field was edited since the last answer: the form's own answer is then no longer news.
  const [answer, setAnswer] = useState<{ state: BillingSaveState; edited: boolean }>({
    state,
    edited: false,
  });
  if (answer.state !== state) setAnswer({ state, edited: false });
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
    state.status === "idle" || state.status === "invalid" || state.status === "saved"
      ? null
      : t(`problems.${state.status}`);
  const saved = state.status === "saved" && !answer.edited && !pending;
  return (
    <Card className="flex flex-col gap-4 p-5" id="billing-account">
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold">{t("title")}</h2>
        <p className="text-sm text-muted-foreground">{t("lead")}</p>
      </div>
      <form
        action={action}
        className="flex max-w-2xl flex-col gap-4"
        noValidate
        onChange={() => setAnswer((now) => ({ ...now, edited: true }))}
      >
        <input type="hidden" name="locale" value={locale} />
        <input type="hidden" name="business" value={businessId} />
        {/* A new answer starts the fields again from what it holds: what was stored, or what was typed. */}
        <div key={JSON.stringify(shown)} className="flex flex-col gap-4">
          {BILLING_FIELDS.map((name) => {
            const bad = refused.includes(name);
            const hint = name === "tax_number" ? `${id}-${name}-hint` : undefined;
            const described = [hint, bad ? `${id}-${name}-error` : undefined]
              .filter(Boolean)
              .join(" ");
            return (
              <div key={name} className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-${name}`}>{t(`fields.${name}`)}</Label>
                <Input
                  id={`${id}-${name}`}
                  name={name}
                  type={INPUT_TYPES[name]}
                  autoComplete={AUTOCOMPLETE[name]}
                  defaultValue={shown[name]}
                  inputMode={name === "tax_number" ? "numeric" : undefined}
                  dir={name === "billing_email" || name === "tax_number" ? "ltr" : undefined}
                  aria-invalid={bad || undefined}
                  aria-describedby={described || undefined}
                />
                {hint && <FieldHint id={hint}>{t("taxNumberHint")}</FieldHint>}
                <FieldError id={`${id}-${name}-error`} role="alert">
                  {bad ? t(`problems.${name}`) : null}
                </FieldError>
              </div>
            );
          })}
        </div>
        <div role="status" className="not-empty:mt-1">
          {saved && (
            <Alert tone="success">
              <p>{t("saved")}</p>
            </Alert>
          )}
        </div>
        <div role="alert" className="not-empty:mt-1">
          {message !== null && (
            <Alert tone="danger">
              <p>{message}</p>
            </Alert>
          )}
        </div>
        <div>
          <SubmitButton label={t("save")} pendingLabel={t("saving")} />
        </div>
      </form>
    </Card>
  );
}

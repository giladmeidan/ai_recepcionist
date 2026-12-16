"use client";

import { useActionState, useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, FieldError, FieldHint, Input, Label, buttonVariants, cn } from "@aibos/ui";
import type { AccountView } from "../api/billing";
import { saveBillingAccountAction } from "../business/billing-actions";
import {
  BILLING_FIELDS,
  type BillingField,
  type BillingSaveState,
  type BillingValues,
} from "../business/billing-fields";
import { orUnavailable } from "../business/or-unavailable";
import { BuildingIcon, PencilIcon } from "./billing-icons";
import { BillingCard, CardHead } from "./billing-parts";
import { SubmitButton } from "./submit-button";

// The buyer's details for a tax invoice (T452): legal name, tax number, address and the address invoices are sent to.
// The owner and an administrator edit them; the API checks each field and answers with the ones it refused. What was
// typed stays after a refusal; after a save the fields show what was stored (the tax number comes back without its
// spaces and dashes). The "saved" notice goes away as soon as a field is edited again.
// T459: the card reads first (the four details, "not entered" for an empty one) and the form opens under
// "עדכון פרטים". It opens by itself while nothing is entered, and after a refusal or a failure (so the fields the API
// named are in view); it stays open after a save, and the read view shows what was stored, never what was refused.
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
  // What is stored: the page's read, then what the last save stored (the action does not reload the page). The read
  // view shows only this, never what was typed and refused.
  const [stored, setStored] = useState<BillingValues>(() =>
    state.status === "saved"
      ? state.values
      : {
          legal_name: account.legal_name ?? "",
          tax_number: account.tax_number ?? "",
          address: account.address ?? "",
          billing_email: account.billing_email ?? "",
        },
  );
  const nothingEntered = BILLING_FIELDS.every((name) => !stored[name]);
  // The form stays open once opened (after a save too, so the focus stays on its button); it opens by itself while
  // nothing is entered and after an answer that is not a save, so the fields the API named are in view.
  const [open, setOpen] = useState(nothingEntered || state.status !== "idle");
  if (answer.state !== state) {
    setAnswer({ state, edited: false });
    if (state.status === "saved") setStored(state.values);
    else if (state.status !== "idle") setOpen(true);
  }
  // The fields: what the last answer holds (what was stored, or what was typed), else what is stored.
  const shown: BillingValues = "values" in state && state.values ? state.values : stored;
  const refused = state.status === "invalid" ? state.fields : [];
  const message =
    state.status === "idle" || state.status === "invalid" || state.status === "saved"
      ? null
      : t(`problems.${state.status}`);
  const saved = state.status === "saved" && !answer.edited && !pending;
  return (
    <BillingCard id="billing-account" className="scroll-mt-6">
      <CardHead icon={<BuildingIcon />} title={t("title")} lead={t("lead")} />
      <dl className="flex flex-col divide-y divide-border text-sm" data-account-summary>
        {BILLING_FIELDS.map((name) => (
          <div
            key={name}
            className="flex flex-col gap-0.5 py-2.5 first:pt-0 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4"
          >
            <dt className="text-muted-foreground">{t(`fields.${name}`)}</dt>
            <dd
              className={cn(
                "min-w-0 break-words sm:text-end",
                !stored[name] && "text-muted-foreground",
              )}
            >
              {stored[name] ? (
                <bdi dir={name === "billing_email" || name === "tax_number" ? "ltr" : undefined}>
                  {stored[name]}
                </bdi>
              ) : (
                t("notEntered")
              )}
            </dd>
          </div>
        ))}
      </dl>
      <div role="status" className="empty:-mt-4">
        {saved && (
          <Alert tone="success">
            <p>{t("saved")}</p>
          </Alert>
        )}
      </div>
      <details
        className="group mt-auto"
        open={open}
        onToggle={(event) => setOpen(event.currentTarget.open)}
      >
        <summary
          className={cn(
            buttonVariants({ variant: "secondary", size: "sm" }),
            "w-fit cursor-pointer list-none text-brand [&::-webkit-details-marker]:hidden",
          )}
        >
          <PencilIcon />
          {t("edit")}
        </summary>
        <form
          action={action}
          className="mt-4 flex flex-col gap-4"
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
      </details>
    </BillingCard>
  );
}

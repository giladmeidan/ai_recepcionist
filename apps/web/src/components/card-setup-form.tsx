"use client";

import { useActionState, useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Checkbox, FieldError } from "@aibos/ui";
import { startCardSetupAction } from "../business/card-actions";
import type { CardStartState } from "../business/card-setup";
import { orUnavailable } from "../business/or-unavailable";
import { SubmitButton } from "./submit-button";

// The consent to be charged automatically, and the way to the card page (T460). Nothing starts without the tick: the
// browser asks for it, the action checks it and the API takes only the wording's version.
const START: CardStartState = { status: "idle" };
const start = orUnavailable<CardStartState>(startCardSetupAction, () => ({
  status: "unavailable",
}));

export function CardSetupForm({ businessId }: { businessId: string }) {
  const t = useTranslations("Billing.cardSetup");
  const locale = useLocale();
  const id = useId();
  const [state, action] = useActionState(start, START);
  return (
    <form action={action} className="flex flex-col gap-4">
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <Checkbox name="consent" value="yes" required className="items-start">
        <span>{t("consent")}</span>
      </Checkbox>
      <div role="alert" className="empty:hidden">
        {state.status !== "idle" && (
          <FieldError id={`${id}-problem`}>{t(`problems.${state.status}`)}</FieldError>
        )}
      </div>
      <SubmitButton label={t("continue")} pendingLabel={t("continuing")} className="w-fit" />
    </form>
  );
}

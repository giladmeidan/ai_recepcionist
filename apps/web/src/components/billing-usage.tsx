import { useFormatter, useTranslations } from "next-intl";
import type { SubscriptionView } from "../api/billing";
import { METRIC_LABELS } from "./billing-labels";

// The usage of the current period (T453, T455): what the bill counts, against what the subscription includes. The
// rows come from the API's own period windows (`usage` and `trial_usage` of the subscription or of the preview), so
// this list and the preview's lines are one count, and the allowance shown is the one the bill uses: the part of the
// period after the trial, in proportion. The trial's units are listed apart, with no allowance, because they are not
// billed.
export function BillingUsage({
  usage,
  trialUsage,
  trialEndDay,
  nested = false,
}: {
  usage: SubscriptionView["usage"];
  trialUsage: SubscriptionView["trial_usage"];
  trialEndDay: string | null;
  // Inside the preview card, under its own heading, rather than a card of its own.
  nested?: boolean;
}) {
  const t = useTranslations("Billing");
  const format = useFormatter();
  const Heading = nested ? "h3" : "h2";
  const metric = (code: string) => {
    const label = METRIC_LABELS[code];
    return label ? t(`usage.metrics.${label}`) : code;
  };
  return (
    <div className="flex flex-col gap-3" data-usage>
      <div className="flex flex-col gap-1">
        <Heading className={nested ? "text-base font-semibold" : "text-lg font-semibold"}>
          {t("usage.title")}
        </Heading>
        <p className="text-sm text-muted-foreground">{t("usage.lead")}</p>
      </div>
      <ul className="flex flex-col gap-2 text-sm">
        {usage.map((line) => (
          <li
            key={line.metric}
            className="flex items-baseline justify-between gap-3"
            data-metric={line.metric}
          >
            <span>{metric(line.metric)}</span>
            <span className="flex flex-col items-end">
              <span className="whitespace-nowrap" data-used={line.used}>
                {line.included !== null && line.included > 0
                  ? t("usage.usedOf", {
                      used: format.number(line.used),
                      included: format.number(line.included),
                    })
                  : format.number(line.used)}
              </span>
              {line.included === 0 && (
                <span className="text-xs text-muted-foreground">{t("usage.notIncluded")}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
      {usage.some((line) => line.included === null) && (
        <p className="text-xs text-muted-foreground" data-allowance-unknown>
          {t("usage.unknownAllowance")}
        </p>
      )}
      {trialEndDay !== null && trialUsage.length > 0 && (
        <div className="flex flex-col gap-1" data-trial-usage>
          <h4 className="text-sm font-semibold">{t("usage.trial")}</h4>
          <ul className="flex flex-col gap-1 text-sm text-muted-foreground">
            {trialUsage.map((line) => (
              <li
                key={line.metric}
                className="flex items-baseline justify-between gap-3"
                data-trial-metric={line.metric}
              >
                <span>{metric(line.metric)}</span>
                <span className="whitespace-nowrap">{format.number(line.used)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-xs text-muted-foreground">{t("usage.notCounted")}</p>
    </div>
  );
}

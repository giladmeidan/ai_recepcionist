import { useFormatter, useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import type { SubscriptionView } from "../api/billing";
import { BarsIcon, BubbleIcon, CalendarIcon, IconTile, SparkIcon } from "./billing-icons";
import { METRIC_LABELS } from "./billing-labels";
import { BillingCard, CardHead } from "./billing-parts";

// The usage of the current period (T453, T455; drawn as its own card in T459): what the bill counts, against what
// the subscription includes. The rows come from the API's own period windows (`usage` and `trial_usage` of the
// preview when there is one, else of the subscription), so this list and the preview's lines are one count, and
// the allowance shown is the one the bill uses: the part of the period after the trial, in proportion. Nothing
// here is a limit of the screen's own: a bar is drawn only against an allowance the API gave. An allowance of 0 is
// "not included", one the API could not work out (null) is said so. The trial's units are listed apart, with no
// allowance, because they are not billed.
const ICONS = {
  whatsappPart: BubbleIcon,
  turn: SparkIcon,
  booking: CalendarIcon,
} as const;

export function BillingUsage({
  usage,
  trialUsage,
  trialEndDay,
}: {
  usage: SubscriptionView["usage"];
  trialUsage: SubscriptionView["trial_usage"];
  trialEndDay: string | null;
}) {
  const t = useTranslations("Billing");
  const format = useFormatter();
  const metric = (code: string) => {
    const label = METRIC_LABELS[code];
    return label ? t(`usage.metrics.${label}`) : code;
  };
  const trialShown = trialEndDay !== null && trialUsage.length > 0;
  return (
    <BillingCard data-usage>
      <CardHead icon={<BarsIcon />} title={t("usage.title")} lead={t("usage.lead")} />
      <ul className="flex flex-col divide-y divide-border">
        {usage.map((line) => {
          const label = METRIC_LABELS[line.metric];
          const Icon = label ? ICONS[label] : BarsIcon;
          const allowance = line.included !== null && line.included > 0 ? line.included : null;
          // Rounded down, so a bar reads 100 % only once the allowance is used up (999 of 1,000 is 99 %).
          const share = allowance === null ? null : Math.floor((line.used / allowance) * 100) / 100;
          const over = allowance !== null && line.used > allowance;
          return (
            <li
              key={line.metric}
              className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-2 py-3 first:pt-0 last:pb-0 sm:grid-cols-[auto_minmax(0,14rem)_1fr_auto] sm:gap-x-4"
              data-metric={line.metric}
            >
              <IconTile className="row-span-2 sm:row-span-1">
                <Icon />
              </IconTile>
              <div className="flex min-w-0 flex-col">
                <span className="font-medium">{metric(line.metric)}</span>
                <span
                  className="text-small whitespace-nowrap text-muted-foreground"
                  data-used={line.used}
                >
                  {allowance !== null
                    ? t("usage.usedOf", {
                        used: format.number(line.used),
                        included: format.number(allowance),
                      })
                    : format.number(line.used)}
                </span>
              </div>
              <div className="col-start-2 flex items-center gap-3 sm:col-span-2 sm:col-start-auto">
                {share !== null ? (
                  <>
                    <div
                      aria-hidden="true"
                      className="h-2 flex-1 overflow-hidden rounded-sm bg-accent"
                    >
                      <div
                        className={cn("h-full rounded-sm", over ? "bg-warning" : "bg-brand")}
                        style={{ width: `${Math.min(share, 1) * 100}%` }}
                      />
                    </div>
                    <span
                      className={cn(
                        "w-12 shrink-0 text-end text-small font-medium tabular-nums",
                        over ? "text-warning" : "text-foreground",
                      )}
                    >
                      {format.number(share, { style: "percent", maximumFractionDigits: 0 })}
                    </span>
                  </>
                ) : (
                  <span className="text-small text-muted-foreground">
                    {line.included === 0 ? t("usage.notIncluded") : null}
                  </span>
                )}
              </div>
              {over && (
                <p className="col-start-2 text-small text-warning sm:col-span-3">
                  {t("usage.over", { count: format.number(line.used - (allowance ?? 0)) })}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {usage.some((line) => line.included === null) && (
        <p className="text-small text-muted-foreground" data-allowance-unknown>
          {t("usage.unknownAllowance")}
        </p>
      )}
      {trialShown && (
        <div className="flex flex-col gap-2 rounded-lg bg-accent-faint p-3" data-trial-usage>
          <h3 className="text-small font-semibold">{t("usage.trial")}</h3>
          <ul className="flex flex-wrap gap-x-6 gap-y-1 text-small text-muted-foreground">
            {trialUsage.map((line) => (
              <li key={line.metric} className="flex gap-2" data-trial-metric={line.metric}>
                <span>{metric(line.metric)}</span>
                <span className="font-medium whitespace-nowrap text-foreground tabular-nums">
                  {format.number(line.used)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-caption text-muted-foreground">{t("usage.notCounted")}</p>
    </BillingCard>
  );
}
